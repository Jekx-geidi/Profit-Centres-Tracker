-- SYNTHETIC development data. Never apply to a database holding real records.
-- Refuses to run unless the session sets:  set profit_centres.allow_synthetic_seed = 'on';
-- Runs as the migration owner. Nothing here is a real entity, centre, person or amount.

begin;

do $$
begin
  if coalesce(current_setting('profit_centres.allow_synthetic_seed', true), '') <> 'on' then
    raise exception 'synthetic seed refused: set profit_centres.allow_synthetic_seed = ''on'' in a development database only';
  end if;
end $$;

insert into profit_centres.user_roles (actor, role, granted_by) values
  ('reviewer@example.test', 'reviewer', 'seed'),
  ('alex@example.test', 'cost_owner', 'seed'),
  ('sam@example.test', 'cost_owner', 'seed'),
  ('finance@example.test', 'finance', 'seed'),
  ('finance2@example.test', 'finance', 'seed'),
  ('payments@example.test', 'payment_approver', 'seed'),
  ('admin@example.test', 'admin', 'seed'),
  ('pc_pipeline', 'pipeline', 'seed');

insert into profit_centres.legal_entities (id, name, status, confirmed_by, evidence) values
  ('11111111-1111-4111-8111-111111111111', 'SYNTHETIC Entity A', 'confirmed', 'finance@example.test', 'synthetic seed'),
  ('22222222-2222-4222-8222-222222222222', 'SYNTHETIC Entity B', 'proposed', null, null);

insert into profit_centres.cost_centres
  (id, code, name, centre_type, legal_entity_id, authority, authority_ref, status, effective_from, approved_by, approval_evidence) values
  ('aaaaaaaa-0000-4000-8000-000000000001', 'CC-TEST-IT', 'Synthetic IT', 'cost', null, 'omega', 'synthetic:omega:it',
   'approved', '2026-07-01', 'finance@example.test', 'synthetic seed'),
  ('aaaaaaaa-0000-4000-8000-000000000002', 'CC-TEST-SALES', 'Synthetic Sales', 'profit', '11111111-1111-4111-8111-111111111111',
   'xero_tracking', 'synthetic:xero:sales', 'approved', '2026-07-01', 'finance@example.test', 'synthetic seed'),
  ('aaaaaaaa-0000-4000-8000-000000000003', 'CC-TEST-MKT', 'Synthetic Marketing', 'cost', null, 'omega', 'synthetic:omega:mkt',
   'proposed', '2026-07-01', null, null);

insert into profit_centres.business_unit_mappings
  (source_system, source_business_unit, cost_centre_id, effective_from, status, evidence, approved_by) values
  ('fiscus', 'IT', 'aaaaaaaa-0000-4000-8000-000000000001', '2026-07-01', 'approved', 'synthetic seed', 'finance@example.test'),
  ('fiscus', 'Marketing', 'aaaaaaaa-0000-4000-8000-000000000003', '2026-07-01', 'proposed', 'synthetic proposal', null),
  ('fiscus', 'Unknown', null, '2026-07-01', 'rejected', 'Unknown is never mapped', null);

insert into profit_centres.ownership_assignments
  (subject_supplier, legal_entity_id, owner_upn, cost_centre_id, evidence, confidence, effective_from, assigned_by, source_ref) values
  ('Example Cloud', null, 'alex@example.test', 'aaaaaaaa-0000-4000-8000-000000000001', 'synthetic seed', 'high', '2026-01-01', 'seed', 'synthetic'),
  ('Sample Licences', '11111111-1111-4111-8111-111111111111', 'sam@example.test', null, 'synthetic seed', 'low', '2026-01-01', 'seed', 'synthetic');

insert into profit_centres.cost_approval_rules
  (id, rule_code, owner_upn, subject, max_amount, currency, tolerance_pct, valid_from, valid_to, created_by) values
  ('bbbbbbbb-0000-4000-8000-000000000001', 'R-001', 'alex@example.test', 'Example Cloud', 1200.00, 'AUD', 5, '2026-07-01', '2026-12-31', 'seed');

insert into profit_centres.processing_runs (id, run_kind, period, status, operator, tool_version) values
  ('cccccccc-0000-4000-8000-000000000001', 'import', '2026-10', 'running', 'seed', 'synthetic');

select profit_centres.load_expense_line('cccccccc-0000-4000-8000-000000000001', jsonb_build_object(
  'line_id', 'el_410293ea3b3a56f2', 'source_system', 'xero', 'source_id', 'INV-1101', 'line_index', 1,
  'entity_name', 'SYNTHETIC Entity A', 'legal_entity_id', '11111111-1111-4111-8111-111111111111', 'supplier', 'Example Cloud', 'account_code', '6-410', 'description', 'Cloud hosting Oct',
  'amount', '1250.00', 'currency', 'AUD', 'line_date', '2026-10-03', 'fingerprint', repeat('a', 64)));
select profit_centres.load_expense_line('cccccccc-0000-4000-8000-000000000001', jsonb_build_object(
  'line_id', 'el_ccd603c7c53712c5', 'source_system', 'xero', 'source_id', 'INV-1102', 'line_index', 1,
  'entity_name', 'SYNTHETIC Entity A', 'legal_entity_id', '11111111-1111-4111-8111-111111111111', 'supplier', 'Sample Licences', 'account_code', '6-420', 'description', 'Licences Oct',
  'amount', '400.00', 'currency', 'AUD', 'line_date', '2026-10-05', 'fingerprint', repeat('b', 64)));

select profit_centres.record_evidence('cccccccc-0000-4000-8000-000000000001', jsonb_build_object(
  'source_system', 'fiscus', 'account_ref', 'SYNTHETIC balance AUD', 'source_key', 'P-1001',
  'evidence_kind', 'card_payment', 'occurred_on', '2026-10-04', 'fingerprint', repeat('c', 64)));

update profit_centres.processing_runs set status = 'succeeded', finished_at = now()
  where id = 'cccccccc-0000-4000-8000-000000000001';

commit;
