-- 0008 Loader support (Phase 1.5B): keep the expense line's original coding, and raise
-- exceptions idempotently.

begin;
select profit_centres.begin_migration('0008', 'loader support');

-- Original coding as the source recorded it (brief: never overwrite or omit original data).
-- Existing rows keep '' (none exist outside development).
alter table profit_centres.expense_lines
  add column tracking                text not null default '',
  add column recurring_class         text not null default '',
  add column internal_or_passthrough text not null default '';

create or replace function profit_centres.load_expense_line(p_run uuid, p_line jsonb) returns text
language plpgsql as $$
declare
  v_existing profit_centres.expense_lines;
begin
  select * into v_existing from profit_centres.expense_lines where line_id = p_line ->> 'line_id';
  if found then
    if v_existing.fingerprint = p_line ->> 'fingerprint' then
      return 'unchanged';
    end if;
    perform profit_centres.raise_exception_once(p_run, jsonb_build_object(
      'category', 'conflicting_records',
      'subject', v_existing.supplier || ' @ ' || v_existing.entity_name,
      'reason', 'source line changed since it was loaded; the loaded version is kept',
      'information_needed', 'whether the source corrected the line; a correction needs a new source line',
      'period', v_existing.period,
      'expense_line_id', v_existing.id,
      'refs', jsonb_build_array(p_line ->> 'line_id', 'fingerprint:' || (p_line ->> 'fingerprint'))));
    return 'conflict';
  end if;
  insert into profit_centres.expense_lines
    (line_id, source_system, source_id, line_index, entity_name, legal_entity_id, supplier, account_code, description,
     amount, currency, withholding_tax, line_date, fingerprint, loaded_by_run,
     tracking, recurring_class, internal_or_passthrough)
  values (p_line ->> 'line_id', p_line ->> 'source_system', p_line ->> 'source_id', (p_line ->> 'line_index')::int,
          p_line ->> 'entity_name', (p_line ->> 'legal_entity_id')::uuid, p_line ->> 'supplier', p_line ->> 'account_code',
          coalesce(p_line ->> 'description', ''), (p_line ->> 'amount')::numeric, p_line ->> 'currency',
          coalesce((p_line ->> 'withholding_tax')::numeric, 0), (p_line ->> 'line_date')::date, p_line ->> 'fingerprint', p_run,
          coalesce(p_line ->> 'tracking', ''), coalesce(p_line ->> 'recurring_class', ''),
          coalesce(p_line ->> 'internal_or_passthrough', ''));
  return 'inserted';
end $$;

-- An open exception with the same category, subject, reason, period, line, evidence and refs
-- is not raised twice. A resolved one that recurs is raised again, as a new row.
create function profit_centres.raise_exception_once(p_run uuid, p_item jsonb) returns text
language plpgsql as $$
declare
  v_refs text[] := array(select r from jsonb_array_elements_text(coalesce(p_item -> 'refs', '[]'::jsonb)) as t(r) order by r);
  v_line uuid := (p_item ->> 'expense_line_id')::uuid;
  v_evidence uuid := (p_item ->> 'evidence_reference_id')::uuid;
begin
  perform pg_advisory_xact_lock(hashtext('profit_centres.financial_exceptions'));
  if exists (select 1 from profit_centres.financial_exceptions
             where status = 'open' and category = p_item ->> 'category' and subject = p_item ->> 'subject'
               and reason = p_item ->> 'reason' and period is not distinct from p_item ->> 'period'
               and expense_line_id is not distinct from v_line and evidence_reference_id is not distinct from v_evidence
               and refs = v_refs) then
    return 'unchanged';
  end if;
  insert into profit_centres.financial_exceptions
    (category, subject, reason, information_needed, period, expense_line_id, evidence_reference_id, refs, raised_by_run)
  values (p_item ->> 'category', p_item ->> 'subject', p_item ->> 'reason', p_item ->> 'information_needed',
          p_item ->> 'period', v_line, v_evidence, v_refs, p_run);
  return 'inserted';
end $$;

-- record_evidence raised its conflict exception directly; route it through the idempotent path.
create or replace function profit_centres.record_evidence(p_run uuid, p_ref jsonb) returns text
language plpgsql as $$
declare
  v_version text := coalesce(p_ref ->> 'source_version', '');
  -- 16 hex chars of sha256("system:account:key"): the same value persistence.pseudonym() computes
  v_pseudonym text := left(encode(sha256(convert_to(
    (p_ref ->> 'source_system') || ':' || (p_ref ->> 'account_ref') || ':' || (p_ref ->> 'source_key'), 'UTF8')), 'hex'), 16);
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
    -- The account label can name a person and exceptions are readable by every role:
    -- the subject and refs carry a pseudonym; Finance follows evidence_reference_id.
    perform profit_centres.raise_exception_once(p_run, jsonb_build_object(
      'category', 'conflicting_records',
      'subject', (p_ref ->> 'source_system') || ' evidence ' || v_pseudonym,
      'reason', 'the same source record arrived with different content; no copy is used',
      'information_needed', 'the source owner says which copy is current, or issues a newer version',
      'evidence_reference_id', v_new,
      'refs', jsonb_build_array('evidence:' || v_pseudonym)));
    return 'conflict';
  end if;
  return 'inserted';
end $$;

grant execute on function profit_centres.raise_exception_once(uuid, jsonb) to profit_centres_app;

-- Fix for 0002/0004: the overlap triggers called assert_no_overlap, which the app role may
-- not execute, so Finance could not add ownership, mappings or account→entity rows. Granting
-- EXECUTE would let any app user call that owner-rights function directly with their own
-- SQL fragment. Instead the trigger functions (which cannot be called directly) run with
-- owner rights, and assert_no_overlap stays owner-only.
alter function profit_centres.check_mapping_overlap() security definer set search_path = profit_centres, pg_temp;
alter function profit_centres.check_account_entity_overlap() security definer set search_path = profit_centres, pg_temp;
alter function profit_centres.check_ownership_overlap() security definer set search_path = profit_centres, pg_temp;
revoke all on function profit_centres.assert_no_overlap(text, text, text, uuid, date, date) from public;

commit;
