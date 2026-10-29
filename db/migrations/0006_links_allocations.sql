-- 0006 Verified links (bank/card evidence → accounting document; cost → revenue) and
-- shared-cost allocations.

begin;
select profit_centres.begin_migration('0006', 'links and allocations');

-- "This bank/card line pays this accounting document." Only a verified link counts, and
-- the verifier must not be the proposer. Profit Centres never creates these by guessing.
create table profit_centres.settlement_links (
  id                    uuid primary key default gen_random_uuid(),
  evidence_reference_id uuid not null references profit_centres.evidence_references (id),
  expense_line_id       uuid not null references profit_centres.expense_lines (id),
  method                text not null check (method in ('source_stated_match', 'manual')),
  evidence              text not null check (length(trim(evidence)) > 0),
  status                text not null default 'candidate' check (status in ('candidate', 'verified', 'rejected')),
  proposed_by           text not null default profit_centres.current_actor(),
  proposed_at           timestamptz not null default now(),
  decided_by            text,
  decided_at            timestamptz,
  unique (evidence_reference_id, expense_line_id),
  check ((status = 'candidate') = (decided_by is null and decided_at is null))
);

-- Cost → customer revenue (Paul's $4 → $5 licence). Hard only when verified with a shared ID
-- or procurement link; any other method can never be verified (revenue.py semantics).
create table profit_centres.revenue_evidence_links (
  id                uuid primary key default gen_random_uuid(),
  expense_line_id   uuid not null references profit_centres.expense_lines (id),
  revenue_system    text not null,
  revenue_record_id text not null,
  customer_key      text,
  method            text not null check (method in ('direct_id', 'procurement_link', 'agreement_addition', 'manual')),
  confidence        text not null check (confidence in ('high', 'medium', 'low')),
  evidence          text not null check (length(trim(evidence)) > 0),
  status            text not null default 'candidate' check (status in ('candidate', 'verified', 'rejected')),
  is_hard           boolean generated always as (status = 'verified') stored,
  proposed_by       text not null default profit_centres.current_actor(),
  proposed_at       timestamptz not null default now(),
  decided_by        text,
  decided_at        timestamptz,
  unique (expense_line_id, revenue_system, revenue_record_id),
  check (status <> 'verified' or method in ('direct_id', 'procurement_link')),
  check ((status = 'candidate') = (decided_by is null and decided_at is null))
);

-- Both link tables: a candidate is decided once, by someone else; nothing else changes.
create function profit_centres.guard_link_decision() returns trigger
language plpgsql as $$
begin
  if old.status <> 'candidate' then
    raise exception 'link % is already %', old.id, old.status using errcode = 'insufficient_privilege';
  end if;
  if (to_jsonb(new) - array['status', 'decided_by', 'decided_at', 'is_hard'])
     is distinct from (to_jsonb(old) - array['status', 'decided_by', 'decided_at', 'is_hard']) then
    raise exception 'only the decision on a link may change';
  end if;
  new.decided_by := profit_centres.current_actor();
  new.decided_at := now();
  if new.decided_by = old.proposed_by then
    raise exception 'the person who proposed a link cannot decide it' using errcode = 'insufficient_privilege';
  end if;
  return new;
end $$;
create trigger settlement_links_guard before update on profit_centres.settlement_links
  for each row execute function profit_centres.guard_link_decision();
create trigger settlement_links_no_delete before delete on profit_centres.settlement_links
  for each row execute function profit_centres.forbid_change();
create trigger revenue_links_guard before update on profit_centres.revenue_evidence_links
  for each row execute function profit_centres.guard_link_decision();
create trigger revenue_links_no_delete before delete on profit_centres.revenue_evidence_links
  for each row execute function profit_centres.forbid_change();

-- A shared-cost split of one accounting expense line (allocations.py). Only expense_lines can
-- be allocated, so bank/card evidence can never be counted as expense. Append-only: a
-- different split is a new allocation in a new run.
create table profit_centres.cost_allocations (
  id              uuid primary key default gen_random_uuid(),
  expense_line_id uuid not null references profit_centres.expense_lines (id),
  run_id          uuid not null references profit_centres.processing_runs (id),
  driver          text not null check (length(trim(driver)) > 0),     -- no split without a named basis
  basis           text not null check (length(trim(basis)) > 0),
  rounding        text not null default 'truncate to the cent; leftover cents to largest remainders, ties by centre',
  created_by      text not null default profit_centres.current_actor(),
  created_at      timestamptz not null default now(),
  unique (expense_line_id, run_id)
);

create table profit_centres.allocation_lines (
  id              uuid primary key default gen_random_uuid(),
  allocation_id   uuid not null references profit_centres.cost_allocations (id),
  cost_centre_id  uuid not null references profit_centres.cost_centres (id),
  driver_quantity numeric(20, 6) not null check (driver_quantity >= 0),
  share_pct       numeric(9, 4) not null check (share_pct between 0 and 100),
  amount          numeric(18, 2) not null,
  unique (allocation_id, cost_centre_id)
);

create function profit_centres.guard_allocation_line() returns trigger
language plpgsql as $$
begin
  if not exists (select 1 from profit_centres.cost_centres where id = new.cost_centre_id and status = 'approved') then
    raise exception 'costs can only be allocated to an approved centre';
  end if;
  return new;
end $$;
create trigger allocation_lines_approved_centre before insert on profit_centres.allocation_lines
  for each row execute function profit_centres.guard_allocation_line();

-- Checked at commit: the lines of a split add up exactly to the expense line's amount.
create function profit_centres.check_allocation_total() returns trigger
language plpgsql as $$
declare
  v_allocation uuid;
  v_expected numeric;
  v_actual numeric;
begin
  if tg_table_name = 'allocation_lines' then v_allocation := new.allocation_id; else v_allocation := new.id; end if;
  select l.amount into v_expected
  from profit_centres.cost_allocations a join profit_centres.expense_lines l on l.id = a.expense_line_id
  where a.id = v_allocation;
  select coalesce(sum(amount), 0) into v_actual from profit_centres.allocation_lines where allocation_id = v_allocation;
  if v_actual <> v_expected then
    raise exception 'allocation % lines total %, expense line is %', v_allocation, v_actual, v_expected;
  end if;
  return null;
end $$;
create constraint trigger allocation_lines_total after insert on profit_centres.allocation_lines
  deferrable initially deferred for each row execute function profit_centres.check_allocation_total();
create constraint trigger cost_allocations_total after insert on profit_centres.cost_allocations
  deferrable initially deferred for each row execute function profit_centres.check_allocation_total();

create trigger cost_allocations_append_only before update or delete on profit_centres.cost_allocations
  for each row execute function profit_centres.forbid_change();
create trigger allocation_lines_append_only before update or delete on profit_centres.allocation_lines
  for each row execute function profit_centres.forbid_change();

commit;
