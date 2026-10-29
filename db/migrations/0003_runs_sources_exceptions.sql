-- 0003 Processing runs and input provenance; accounting expense lines; references to
-- bank/card evidence; financial exceptions.
--
-- Double counting is prevented by structure: only expense_lines (accounting documents)
-- carry amounts. Bank and card lines (Fiscus, bank imports) are stored as references with
-- a fingerprint and no amount, so they can never be summed or allocated as expense.

begin;
select profit_centres.begin_migration('0003', 'runs, sources, exceptions');

create table profit_centres.processing_runs (
  id                uuid primary key default gen_random_uuid(),
  run_kind          text not null check (run_kind in ('run', 'review', 'import', 'allocation')),
  period            char(7) check (period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
  status            text not null default 'running' check (status in ('running', 'succeeded', 'failed')),
  operator          text not null default profit_centres.current_actor(),
  tool_version      text not null,
  parameters        jsonb not null default '{}'::jsonb,
  outputs           jsonb not null default '{}'::jsonb,
  live_system_calls jsonb not null default '[]'::jsonb check (jsonb_typeof(live_system_calls) = 'array'),
  started_at        timestamptz not null default now(),
  finished_at       timestamptz,
  check ((status = 'running') = (finished_at is null))
);

-- A finished run is history: nothing about it may change.
create function profit_centres.guard_run_update() returns trigger
language plpgsql as $$
begin
  if old.status <> 'running' then
    raise exception 'run % is finished and cannot change', old.id using errcode = 'insufficient_privilege';
  end if;
  if (new.id, new.run_kind, new.period, new.operator, new.tool_version, new.parameters, new.started_at)
     is distinct from (old.id, old.run_kind, old.period, old.operator, old.tool_version, old.parameters, old.started_at) then
    raise exception 'only status, outputs, live_system_calls and finished_at may change on a run';
  end if;
  return new;
end $$;
create trigger processing_runs_guard before update on profit_centres.processing_runs
  for each row execute function profit_centres.guard_run_update();
create trigger processing_runs_no_delete before delete on profit_centres.processing_runs
  for each row execute function profit_centres.forbid_change();

create table profit_centres.run_inputs (
  id        uuid primary key default gen_random_uuid(),
  run_id    uuid not null references profit_centres.processing_runs (id),
  label     text not null,
  file_name text not null,
  sha256    char(64) not null check (sha256 ~ '^[0-9a-f]{64}$'),
  unique (run_id, label)
);

create function profit_centres.guard_run_input() returns trigger
language plpgsql as $$
begin
  if not exists (select 1 from profit_centres.processing_runs where id = new.run_id and status = 'running') then
    raise exception 'inputs can only be recorded while run % is running', new.run_id;
  end if;
  return new;
end $$;
create trigger run_inputs_while_running before insert on profit_centres.run_inputs
  for each row execute function profit_centres.guard_run_input();
create trigger run_inputs_append_only before update or delete on profit_centres.run_inputs
  for each row execute function profit_centres.forbid_change();

-- Accounting expense lines (Xero documents; GEIDIMCP-46 v0 export today, replica later).
-- line_id is the stable ID from model.make_line_id. Immutable once loaded.
create table profit_centres.expense_lines (
  id              uuid primary key default gen_random_uuid(),
  line_id         text not null unique check (line_id ~ '^el_[0-9a-f]{16}$'),
  source_system   text not null,
  source_id       text not null,
  line_index      integer not null check (line_index >= 0),
  entity_name     text not null,                                   -- as the source states it
  legal_entity_id uuid references profit_centres.legal_entities (id), -- only once Finance confirms
  supplier        text not null,
  account_code    text not null,
  description     text not null default '',
  amount          numeric(18, 2) not null,                         -- credits are negative, as in the source
  currency        char(3) not null check (currency ~ '^[A-Z]{3}$'),
  withholding_tax numeric(18, 2) not null default 0,
  line_date       date not null,
  period          char(7) generated always as (
                    lpad(extract(year from line_date)::int::text, 4, '0') || '-'
                    || lpad(extract(month from line_date)::int::text, 2, '0')) stored,
  fingerprint     char(64) not null check (fingerprint ~ '^[0-9a-f]{64}$'),
  loaded_by_run   uuid not null references profit_centres.processing_runs (id),
  loaded_at       timestamptz not null default now(),
  unique (source_system, entity_name, source_id, line_index)
);
create trigger expense_lines_append_only before update or delete on profit_centres.expense_lines
  for each row execute function profit_centres.forbid_change();

-- References to bank/card lines held elsewhere (Fiscus, a bank import). No amount, no
-- cardholder, no payee: the source keeps the data. account_ref can identify a person's
-- card balance, so only Finance and the pipeline can read this table (0007).
create table profit_centres.evidence_references (
  id             uuid primary key default gen_random_uuid(),
  source_system  text not null,
  account_ref    text not null,
  source_key     text not null,
  source_version text not null default '',
  evidence_kind  text not null check (evidence_kind in ('bank_line', 'card_payment', 'card_fee')),
  occurred_on    date not null,
  fingerprint    char(64) not null check (fingerprint ~ '^[0-9a-f]{64}$'),
  first_seen_run uuid not null references profit_centres.processing_runs (id),
  created_at     timestamptz not null default now(),
  unique (source_system, account_ref, source_key, source_version, fingerprint)
);
create trigger evidence_references_append_only before update or delete on profit_centres.evidence_references
  for each row execute function profit_centres.forbid_change();

create table profit_centres.financial_exceptions (
  id                    uuid primary key default gen_random_uuid(),
  category              text not null check (category in (
                          'ownership', 'business_unit_mapping', 'bank_matching', 'conflicting_records', 'rules',
                          'evidence', 'decisions', 'revenue_link', 'legal_entity', 'source_data')),
  subject               text not null,
  reason                text not null,
  information_needed    text not null,
  period                char(7) check (period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
  expense_line_id       uuid references profit_centres.expense_lines (id),
  evidence_reference_id uuid references profit_centres.evidence_references (id),
  refs                  text[] not null default '{}',
  status                text not null default 'open' check (status in ('open', 'resolved', 'dismissed')),
  raised_by_run         uuid references profit_centres.processing_runs (id),
  raised_by             text not null default profit_centres.current_actor(),
  raised_at             timestamptz not null default now(),
  resolved_by           text,
  resolved_at           timestamptz,
  resolution            text,
  check ((status = 'open') = (resolved_by is null and resolved_at is null and resolution is null))
);
create index financial_exceptions_open_line on profit_centres.financial_exceptions (expense_line_id) where status = 'open';

-- An exception is closed once, with a reason; nothing else about it changes.
create function profit_centres.guard_exception_update() returns trigger
language plpgsql as $$
begin
  if old.status <> 'open' then
    raise exception 'exception % is already %', old.id, old.status using errcode = 'insufficient_privilege';
  end if;
  if (to_jsonb(new) - array['status', 'resolved_by', 'resolved_at', 'resolution'])
     is distinct from (to_jsonb(old) - array['status', 'resolved_by', 'resolved_at', 'resolution']) then
    raise exception 'only the resolution of an exception may change';
  end if;
  new.resolved_by := profit_centres.current_actor();
  new.resolved_at := now();
  return new;
end $$;
create trigger financial_exceptions_guard before update on profit_centres.financial_exceptions
  for each row execute function profit_centres.guard_exception_update();
create trigger financial_exceptions_no_delete before delete on profit_centres.financial_exceptions
  for each row execute function profit_centres.forbid_change();

-- Idempotent loaders. Same key, same fingerprint: 'unchanged'. Same key, different
-- fingerprint: the new copy is not loaded (expense line) or kept beside the old one
-- (evidence), and a conflicting_records exception is raised. Nothing is overwritten.
create function profit_centres.load_expense_line(p_run uuid, p_line jsonb) returns text
language plpgsql as $$
declare
  v_existing profit_centres.expense_lines;
begin
  select * into v_existing from profit_centres.expense_lines where line_id = p_line ->> 'line_id';
  if found then
    if v_existing.fingerprint = p_line ->> 'fingerprint' then
      return 'unchanged';
    end if;
    insert into profit_centres.financial_exceptions
      (category, subject, reason, information_needed, period, expense_line_id, refs, raised_by_run)
    values ('conflicting_records', v_existing.supplier || ' @ ' || v_existing.entity_name,
            'source line changed since it was loaded; the loaded version is kept',
            'whether the source corrected the line; a correction needs a new source line',
            v_existing.period, v_existing.id, array[p_line ->> 'line_id', 'fingerprint:' || (p_line ->> 'fingerprint')], p_run);
    return 'conflict';
  end if;
  insert into profit_centres.expense_lines
    (line_id, source_system, source_id, line_index, entity_name, legal_entity_id, supplier, account_code, description,
     amount, currency, withholding_tax, line_date, fingerprint, loaded_by_run)
  values (p_line ->> 'line_id', p_line ->> 'source_system', p_line ->> 'source_id', (p_line ->> 'line_index')::int,
          p_line ->> 'entity_name', (p_line ->> 'legal_entity_id')::uuid, p_line ->> 'supplier', p_line ->> 'account_code', coalesce(p_line ->> 'description', ''),
          (p_line ->> 'amount')::numeric, p_line ->> 'currency', coalesce((p_line ->> 'withholding_tax')::numeric, 0),
          (p_line ->> 'line_date')::date, p_line ->> 'fingerprint', p_run);
  return 'inserted';
end $$;

create function profit_centres.record_evidence(p_run uuid, p_ref jsonb) returns text
language plpgsql as $$
declare
  v_version text := coalesce(p_ref ->> 'source_version', '');
  v_new uuid;
begin
  if exists (select 1 from profit_centres.evidence_references
             where source_system = p_ref ->> 'source_system' and account_ref = p_ref ->> 'account_ref'
               and source_key = p_ref ->> 'source_key' and source_version = v_version
               and fingerprint = p_ref ->> 'fingerprint') then
    return 'unchanged';
  end if;
  insert into profit_centres.evidence_references
    (source_system, account_ref, source_key, source_version, evidence_kind, occurred_on, fingerprint, first_seen_run)
  values (p_ref ->> 'source_system', p_ref ->> 'account_ref', p_ref ->> 'source_key', v_version,
          p_ref ->> 'evidence_kind', (p_ref ->> 'occurred_on')::date, p_ref ->> 'fingerprint', p_run)
  returning id into v_new;
  if exists (select 1 from profit_centres.evidence_references
             where source_system = p_ref ->> 'source_system' and account_ref = p_ref ->> 'account_ref'
               and source_key = p_ref ->> 'source_key' and source_version = v_version and id <> v_new) then
    insert into profit_centres.financial_exceptions
      (category, subject, reason, information_needed, evidence_reference_id, refs, raised_by_run)
    values ('conflicting_records', (p_ref ->> 'source_system') || ' ' || (p_ref ->> 'source_key'),
            'the same source record arrived with different content; no copy is used',
            'the source owner says which copy is current, or issues a newer version',
            v_new, array[(p_ref ->> 'source_system') || ':' || (p_ref ->> 'source_key')], p_run);
    return 'conflict';
  end if;
  return 'inserted';
end $$;

commit;
