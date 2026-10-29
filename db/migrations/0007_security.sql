-- 0007 Security: audit triggers, row-level security, least-privilege grants, Supabase roles.
--
-- PROPOSED role model; Finance has not confirmed the boundaries (docs/DATABASE.md §5).
--   reviewer          reads registers, decisions, allocations, exceptions
--   cost_owner        records cost decisions and standing rules for themselves only
--   finance           keeps reference registers, ownership, links, exceptions; reads evidence and audit
--   payment_approver  records payment decisions only
--   admin             grants and revokes roles (never their own); reads audit
--   pipeline          records runs, expense lines, evidence references, exceptions, allocations
-- Nobody, including admin, may update or delete approval history; no role has DELETE at all.

begin;
select profit_centres.begin_migration('0007', 'security');

-- Audit every write to a table that holds records.
do $$
declare t text;
begin
  foreach t in array array[
    'user_roles', 'legal_entities', 'cost_centres', 'business_unit_mappings', 'source_account_entities',
    'processing_runs', 'run_inputs', 'expense_lines', 'evidence_references', 'financial_exceptions',
    'ownership_assignments', 'cost_approval_rules', 'cost_approval_decisions', 'payment_approval_decisions',
    'settlement_links', 'revenue_evidence_links', 'cost_allocations', 'allocation_lines']
  loop
    execute format('create trigger %I after insert or update on profit_centres.%I '
                   'for each row execute function profit_centres.audit_row()', t || '_audit', t);
  end loop;
end $$;

-- RLS on every table. The migration owner (a trusted login, never the app) is not subject to
-- RLS, so SECURITY DEFINER helpers work; the app role always is.
do $$
declare t text;
begin
  for t in select tablename from pg_tables where schemaname = 'profit_centres' loop
    execute format('alter table profit_centres.%I enable row level security', t);
  end loop;
end $$;

-- Short names for the checks used below.
create function profit_centres.is_actor(p text) returns boolean language sql stable as $$
  select lower(p) = profit_centres.current_actor()
$$;

-- schema_migrations, audit
create policy read on profit_centres.schema_migrations for select using (profit_centres.has_any_role());
create policy read on profit_centres.audit_events for select
  using (profit_centres.has_role('finance') or profit_centres.has_role('admin'));

-- user_roles: see your own; admins manage everyone else's
create policy read on profit_centres.user_roles for select
  using (profit_centres.is_actor(actor) or profit_centres.has_role('admin'));
create policy grant_role on profit_centres.user_roles for insert
  with check (profit_centres.has_role('admin') and not profit_centres.is_actor(actor));
create policy revoke_role on profit_centres.user_roles for update
  using (profit_centres.has_role('admin') and not profit_centres.is_actor(actor))
  with check (profit_centres.has_role('admin') and not profit_centres.is_actor(actor));

-- Reference registers: everyone with a role reads; Finance writes
do $$
declare t text;
begin
  foreach t in array array['legal_entities', 'cost_centres', 'business_unit_mappings', 'ownership_assignments'] loop
    execute format('create policy read on profit_centres.%I for select using (profit_centres.has_any_role())', t);
    execute format('create policy finance_insert on profit_centres.%I for insert with check (profit_centres.has_role(''finance''))', t);
    execute format('create policy finance_update on profit_centres.%I for update using (profit_centres.has_role(''finance'')) '
                   'with check (profit_centres.has_role(''finance''))', t);
  end loop;
end $$;

-- Source account → entity: account labels can name a person, so not for every role
create policy read on profit_centres.source_account_entities for select
  using (profit_centres.has_role('finance') or profit_centres.has_role('pipeline'));
create policy finance_insert on profit_centres.source_account_entities for insert
  with check (profit_centres.has_role('finance'));
create policy finance_update on profit_centres.source_account_entities for update
  using (profit_centres.has_role('finance')) with check (profit_centres.has_role('finance'));

-- Standing rules: an owner keeps their own; Finance can revoke any
create policy read on profit_centres.cost_approval_rules for select using (profit_centres.has_any_role());
create policy owner_or_finance_insert on profit_centres.cost_approval_rules for insert
  with check ((profit_centres.has_role('cost_owner') and profit_centres.is_actor(owner_upn)) or profit_centres.has_role('finance'));
create policy owner_or_finance_revoke on profit_centres.cost_approval_rules for update
  using ((profit_centres.has_role('cost_owner') and profit_centres.is_actor(owner_upn)) or profit_centres.has_role('finance'))
  with check ((profit_centres.has_role('cost_owner') and profit_centres.is_actor(owner_upn)) or profit_centres.has_role('finance'));

-- Runs, inputs, expense lines, allocations: read by any role; written by the pipeline
-- (Finance may also record allocations)
do $$
declare t text;
begin
  foreach t in array array['processing_runs', 'run_inputs', 'expense_lines', 'cost_allocations', 'allocation_lines'] loop
    execute format('create policy read on profit_centres.%I for select using (profit_centres.has_any_role())', t);
  end loop;
end $$;
create policy pipeline_insert on profit_centres.processing_runs for insert with check (profit_centres.has_role('pipeline'));
create policy pipeline_update on profit_centres.processing_runs for update
  using (profit_centres.has_role('pipeline')) with check (profit_centres.has_role('pipeline'));
create policy pipeline_insert on profit_centres.run_inputs for insert with check (profit_centres.has_role('pipeline'));
create policy pipeline_insert on profit_centres.expense_lines for insert with check (profit_centres.has_role('pipeline'));
create policy pipeline_or_finance_insert on profit_centres.cost_allocations for insert
  with check (profit_centres.has_role('pipeline') or profit_centres.has_role('finance'));
create policy pipeline_or_finance_insert on profit_centres.allocation_lines for insert
  with check (profit_centres.has_role('pipeline') or profit_centres.has_role('finance'));

-- Evidence references hold source identifiers (account labels): Finance and the pipeline only
create policy read on profit_centres.evidence_references for select
  using (profit_centres.has_role('finance') or profit_centres.has_role('pipeline'));
create policy pipeline_insert on profit_centres.evidence_references for insert with check (profit_centres.has_role('pipeline'));

-- Exceptions: visible to every role (they are the point); raised by the pipeline or Finance; closed by Finance
create policy read on profit_centres.financial_exceptions for select using (profit_centres.has_any_role());
create policy raise on profit_centres.financial_exceptions for insert
  with check (profit_centres.has_role('pipeline') or profit_centres.has_role('finance'));
create policy finance_resolve on profit_centres.financial_exceptions for update
  using (profit_centres.has_role('finance')) with check (profit_centres.has_role('finance'));

-- Cost decisions: owners see and record only their own; Finance, reviewers, admin read all
create policy read on profit_centres.cost_approval_decisions for select
  using (profit_centres.is_actor(owner_upn) or profit_centres.has_role('finance')
         or profit_centres.has_role('reviewer') or profit_centres.has_role('admin'));
create policy owner_records on profit_centres.cost_approval_decisions for insert
  with check (profit_centres.has_role('cost_owner') and profit_centres.is_actor(owner_upn));

-- Payment decisions: payment approvers only; never cost owners by virtue of that role
create policy read on profit_centres.payment_approval_decisions for select
  using (profit_centres.has_role('payment_approver') or profit_centres.has_role('finance') or profit_centres.has_role('admin'));
create policy approver_records on profit_centres.payment_approval_decisions for insert
  with check (profit_centres.has_role('payment_approver'));

-- Links: Finance (and reviewers for settlement) read; the pipeline or Finance propose; Finance decides.
-- Revenue links show margin: Finance and admin only until Paul rules on margin visibility.
create policy read on profit_centres.settlement_links for select
  using (profit_centres.has_role('finance') or profit_centres.has_role('reviewer') or profit_centres.has_role('admin'));
create policy read on profit_centres.revenue_evidence_links for select
  using (profit_centres.has_role('finance') or profit_centres.has_role('admin'));
do $$
declare t text;
begin
  foreach t in array array['settlement_links', 'revenue_evidence_links'] loop
    execute format('create policy propose on profit_centres.%I for insert '
                   'with check (profit_centres.has_role(''pipeline'') or profit_centres.has_role(''finance''))', t);
    execute format('create policy finance_decide on profit_centres.%I for update '
                   'using (profit_centres.has_role(''finance'')) with check (profit_centres.has_role(''finance''))', t);
  end loop;
end $$;

-- Grants: everything goes through profit_centres_app. No DELETE, no TRUNCATE, column-level UPDATE.
grant usage on schema profit_centres to profit_centres_app;
grant select on all tables in schema profit_centres to profit_centres_app;
grant insert on profit_centres.user_roles, profit_centres.legal_entities, profit_centres.cost_centres,
  profit_centres.business_unit_mappings, profit_centres.source_account_entities, profit_centres.ownership_assignments,
  profit_centres.cost_approval_rules, profit_centres.processing_runs, profit_centres.run_inputs,
  profit_centres.expense_lines, profit_centres.evidence_references, profit_centres.financial_exceptions,
  profit_centres.cost_approval_decisions, profit_centres.payment_approval_decisions, profit_centres.settlement_links,
  profit_centres.revenue_evidence_links, profit_centres.cost_allocations, profit_centres.allocation_lines
  to profit_centres_app;
grant update (revoked_at, revoked_by) on profit_centres.user_roles to profit_centres_app;
grant update (status, confirmed_by, evidence) on profit_centres.legal_entities to profit_centres_app;
grant update (status, effective_to, approved_by, approval_evidence) on profit_centres.cost_centres to profit_centres_app;
grant update (status, effective_to, evidence, approved_by) on profit_centres.business_unit_mappings to profit_centres_app;
grant update (effective_to) on profit_centres.source_account_entities to profit_centres_app;
grant update (effective_to) on profit_centres.ownership_assignments to profit_centres_app;
grant update (revoked_at, revocation_reason) on profit_centres.cost_approval_rules to profit_centres_app;
grant update (status, finished_at, outputs, live_system_calls) on profit_centres.processing_runs to profit_centres_app;
grant update (status, resolution) on profit_centres.financial_exceptions to profit_centres_app;
grant update (status) on profit_centres.settlement_links to profit_centres_app;
grant update (status) on profit_centres.revenue_evidence_links to profit_centres_app;
grant execute on function profit_centres.current_actor(), profit_centres.has_role(text), profit_centres.has_any_role(),
  profit_centres.is_actor(text), profit_centres.accountable_owner(uuid), profit_centres.rule_covers(uuid, uuid, text),
  profit_centres.load_expense_line(uuid, jsonb), profit_centres.record_evidence(uuid, jsonb),
  profit_centres.verify_cost_decision_chain() to profit_centres_app;
revoke all on all tables in schema profit_centres from public;

-- Supabase: signed-in users act through profit_centres_app; anonymous users get nothing.
-- The schema is not exposed to the Data API by this migration (docs/DATABASE.md §6).
do $$
begin
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'grant profit_centres_app to authenticated';
  end if;
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke all on schema profit_centres from anon';
    execute 'revoke all on all tables in schema profit_centres from anon';
    execute 'revoke all on all functions in schema profit_centres from anon';
  end if;
end $$;

commit;
