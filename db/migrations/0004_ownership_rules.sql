-- 0004 Expense ownership and cost approval rules (registers/owners.csv, approval_rules.csv).

begin;
select profit_centres.begin_migration('0004', 'ownership and cost approval rules');

-- An owner is never inferred: every row names evidence. Periods for one supplier (and
-- entity) may not overlap. Ending an assignment means setting effective_to (0007 grants
-- only that column); a new owner is a new row.
create table profit_centres.ownership_assignments (
  id               uuid primary key default gen_random_uuid(),
  subject_supplier text not null check (length(trim(subject_supplier)) > 0),
  legal_entity_id  uuid references profit_centres.legal_entities (id),   -- null = all entities
  owner_upn        text not null check (owner_upn = lower(owner_upn) and owner_upn ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'),
  cost_centre_id   uuid references profit_centres.cost_centres (id),
  evidence         text not null check (length(trim(evidence)) > 0),
  confidence       text not null check (confidence in ('high', 'medium', 'low')),
  effective_from   date not null,
  effective_to     date,
  assigned_by      text not null default profit_centres.current_actor(),
  source_ref       text,                                                  -- e.g. registers/owners.csv:2
  created_at       timestamptz not null default now(),
  check (effective_to is null or effective_to >= effective_from)
);

create function profit_centres.check_ownership_overlap() returns trigger
language plpgsql as $$
begin
  perform profit_centres.assert_no_overlap('ownership_assignments',
    lower(new.subject_supplier) || '|' || coalesce(new.legal_entity_id::text, '*'),
    'lower(subject_supplier) || ''|'' || coalesce(legal_entity_id::text, ''*'')',
    new.id, new.effective_from, new.effective_to);
  return new;
end $$;
create trigger ownership_assignments_no_overlap before insert or update on profit_centres.ownership_assignments
  for each row execute function profit_centres.check_ownership_overlap();

-- The accountable owner of an expense line on its date: entity-specific assignment first,
-- then an all-entities one (owners.apply_owners). Null if none.
create function profit_centres.accountable_owner(p_expense_line uuid) returns text
language sql stable as $$
  select a.owner_upn
  from profit_centres.expense_lines l
  join profit_centres.ownership_assignments a
    on lower(a.subject_supplier) = lower(l.supplier)
   and (a.legal_entity_id is null or a.legal_entity_id = l.legal_entity_id)
   and l.line_date >= a.effective_from and (a.effective_to is null or l.line_date <= a.effective_to)
  where l.id = p_expense_line
  order by (a.legal_entity_id is null), a.effective_from desc
  limit 1
$$;

create table profit_centres.cost_approval_rules (
  id                uuid primary key default gen_random_uuid(),
  rule_code         text not null unique,
  owner_upn         text not null check (owner_upn = lower(owner_upn) and owner_upn ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'),
  subject           text not null check (length(trim(subject)) > 0),      -- supplier, or * for any the owner owns
  legal_entity_id   uuid references profit_centres.legal_entities (id),   -- null = all entities
  max_amount        numeric(18, 2) not null check (max_amount > 0),
  currency          char(3) not null check (currency ~ '^[A-Z]{3}$'),
  tolerance_pct     numeric(7, 3) not null check (tolerance_pct >= 0),
  valid_from        date not null,
  valid_to          date not null,
  created_by        text not null default profit_centres.current_actor(),
  created_at        timestamptz not null default now(),
  revoked_at        date,
  revoked_by        text,
  revocation_reason text,
  check (valid_to >= valid_from),
  check ((revoked_at is null) = (revoked_by is null) and (revoked_at is null) = (revocation_reason is null))
);
comment on table profit_centres.cost_approval_rules is
  'Standing cost-owner rules ("keep approving for 6 months"). Cost accountability only: never payment approval. '
  'No under-$10 or automatic policy is defined here; that awaits Finance.';

-- A rule's terms never change. It can be revoked once.
create function profit_centres.guard_rule_update() returns trigger
language plpgsql as $$
begin
  if old.revoked_at is not null then
    raise exception 'rule % is already revoked', old.rule_code using errcode = 'insufficient_privilege';
  end if;
  if (to_jsonb(new) - array['revoked_at', 'revoked_by', 'revocation_reason'])
     is distinct from (to_jsonb(old) - array['revoked_at', 'revoked_by', 'revocation_reason']) then
    raise exception 'a rule''s terms cannot change; revoke it and create a new one';
  end if;
  new.revoked_by := profit_centres.current_actor();
  return new;
end $$;
create trigger cost_approval_rules_guard before update on profit_centres.cost_approval_rules
  for each row execute function profit_centres.guard_rule_update();
create trigger cost_approval_rules_no_delete before delete on profit_centres.cost_approval_rules
  for each row execute function profit_centres.forbid_change();

-- Same semantics as approvals.evaluate: same owner, supplier or *, entity, currency, inside the
-- window, before any revocation, a positive amount, at most max_amount × (1 + tolerance/100).
create function profit_centres.rule_covers(p_rule uuid, p_expense_line uuid, p_owner text) returns boolean
language sql stable as $$
  select coalesce((
    select r.owner_upn = lower(p_owner)
       and (r.subject = '*' or lower(r.subject) = lower(l.supplier))
       and (r.legal_entity_id is null or r.legal_entity_id = l.legal_entity_id)
       and r.currency = l.currency
       and l.line_date between r.valid_from and r.valid_to
       and (r.revoked_at is null or l.line_date < r.revoked_at)
       and l.amount > 0
       and l.amount <= r.max_amount * (1 + r.tolerance_pct / 100)
    from profit_centres.cost_approval_rules r, profit_centres.expense_lines l
    where r.id = p_rule and l.id = p_expense_line), false)
$$;

commit;
