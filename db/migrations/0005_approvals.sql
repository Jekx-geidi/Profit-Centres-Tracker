-- 0005 Cost approval decisions (cost-owner accountability) and, separately, payment
-- approval decisions (Finance). Both append-only.

begin;
select profit_centres.begin_migration('0005', 'approvals');

-- "I recognise this cost and it is still needed." Not payment approval.
-- A changed mind is a new row; the latest decided_at for a line is the effective one.
create table profit_centres.cost_approval_decisions (
  id              uuid primary key default gen_random_uuid(),
  chain_pos       bigint not null unique,  -- assigned under a lock, so the chain order is the commit order
  expense_line_id uuid not null references profit_centres.expense_lines (id),
  period          char(7) not null check (period ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
  owner_upn       text not null check (owner_upn = lower(owner_upn)),
  decision        text not null check (decision in ('approved', 'queried', 'rejected', 'auto-approved-by-rule')),
  rule_id         uuid references profit_centres.cost_approval_rules (id),
  decided_at      timestamptz not null,
  channel         text not null check (length(trim(channel)) > 0),
  note            text not null default '',
  recorded_by     text not null,
  recorded_at     timestamptz not null,
  prev_hash       char(64),
  row_hash        char(64) not null,
  unique (expense_line_id, decided_at),
  check ((decision = 'auto-approved-by-rule') = (rule_id is not null))
);
comment on table profit_centres.cost_approval_decisions is
  'Cost-owner accountability decisions. Append-only and hash-chained. Never authorises a payment: see payment_approval_decisions.';

create function profit_centres.cost_decision_hash(d profit_centres.cost_approval_decisions) returns char(64)
language sql immutable as $$
  select encode(sha256(convert_to(concat_ws('|',
    coalesce(d.prev_hash, ''), d.chain_pos::text, d.id::text, d.expense_line_id::text, d.period, d.owner_upn, d.decision,
    coalesce(d.rule_id::text, ''), to_char(d.decided_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
    d.channel, d.note, d.recorded_by, to_char(d.recorded_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')),
    'UTF8')), 'hex')
$$;

-- SECURITY DEFINER: a cost owner sees only their own decisions under RLS, but the chain must
-- be built from every row. current_actor() still names the real caller (session, not definer).
create function profit_centres.prepare_cost_decision() returns trigger
language plpgsql security definer set search_path = profit_centres, pg_temp as $$
declare
  v_line profit_centres.expense_lines;
  v_owner text;
begin
  select * into v_line from profit_centres.expense_lines where id = new.expense_line_id;
  if v_line.period <> new.period then
    raise exception 'line % is dated %, not in %', v_line.line_id, v_line.line_date, new.period;
  end if;
  v_owner := profit_centres.accountable_owner(new.expense_line_id);
  if v_owner is null or v_owner <> new.owner_upn then
    raise exception 'only the accountable owner of line % may record a cost decision on it', v_line.line_id
      using errcode = 'insufficient_privilege';
  end if;
  if new.decision = 'auto-approved-by-rule' then
    if not profit_centres.rule_covers(new.rule_id, new.expense_line_id, new.owner_upn) then
      raise exception 'the cited rule does not cover line %', v_line.line_id;
    end if;
    if exists (select 1 from profit_centres.financial_exceptions
               where expense_line_id = new.expense_line_id and status = 'open') then
      raise exception 'line % has an open exception; a rule cannot approve it', v_line.line_id;
    end if;
  end if;

  new.recorded_by := profit_centres.current_actor();  -- never taken from the client
  new.recorded_at := now();
  perform pg_advisory_xact_lock(hashtext('profit_centres.cost_approval_decisions'));
  select coalesce(max(chain_pos), 0) + 1 into new.chain_pos from profit_centres.cost_approval_decisions;
  select row_hash into new.prev_hash from profit_centres.cost_approval_decisions where chain_pos = new.chain_pos - 1;
  new.row_hash := profit_centres.cost_decision_hash(new);
  return new;
end $$;

create trigger cost_decisions_prepare before insert on profit_centres.cost_approval_decisions
  for each row execute function profit_centres.prepare_cost_decision();
create trigger cost_decisions_append_only before update or delete on profit_centres.cost_approval_decisions
  for each row execute function profit_centres.forbid_change();
create trigger cost_decisions_no_truncate before truncate on profit_centres.cost_approval_decisions
  for each statement execute function profit_centres.forbid_change();

-- Recomputes the chain. Any row returned was altered, removed or reordered outside the triggers.
create function profit_centres.verify_cost_decision_chain() returns table (chain_pos bigint, problem text)
language sql stable as $$
  with ordered as (
    select d.*, lag(d.row_hash) over (order by d.chain_pos) as expected_prev
    from profit_centres.cost_approval_decisions d
  )
  select o.chain_pos, case
           when o.prev_hash is distinct from o.expected_prev then 'prev_hash does not match the row before'
           else 'row_hash does not match the row content' end
  from ordered o
  where o.prev_hash is distinct from o.expected_prev
     or o.row_hash <> profit_centres.cost_decision_hash(
          row(o.id, o.chain_pos, o.expense_line_id, o.period, o.owner_upn, o.decision, o.rule_id, o.decided_at,
              o.channel, o.note, o.recorded_by, o.recorded_at, o.prev_hash, o.row_hash)::profit_centres.cost_approval_decisions)
  order by o.chain_pos
$$;

create view profit_centres.effective_cost_decisions as
  select distinct on (expense_line_id, period) *
  from profit_centres.cost_approval_decisions
  order by expense_line_id, period, decided_at desc, chain_pos desc;

-- PROPOSED. Payment approval belongs to Finance's own process (ApprovalMax was retired; the
-- replacement is not confirmed). This table only keeps the two kinds of approval apart: a
-- cost decision never implies a payment decision, and cost owners cannot write here.
create table profit_centres.payment_approval_decisions (
  id              uuid primary key default gen_random_uuid(),
  seq             bigint generated always as identity unique,
  payment_ref     text not null check (length(trim(payment_ref)) > 0),  -- e.g. xero:<bill id>; a reference only
  legal_entity_id uuid references profit_centres.legal_entities (id),
  decision        text not null check (decision in ('approved', 'rejected', 'held')),
  decided_at      timestamptz not null,
  decided_by      text not null,
  note            text not null default '',
  recorded_at     timestamptz not null default now(),
  unique (payment_ref, decided_at)
);
comment on table profit_centres.payment_approval_decisions is
  'PROPOSED, Finance-only. Payment approval, kept apart from cost-owner decisions. Shape awaits Finance.';

create function profit_centres.prepare_payment_decision() returns trigger
language plpgsql as $$
begin
  new.decided_by := profit_centres.current_actor();
  new.recorded_at := now();
  return new;
end $$;
create trigger payment_decisions_prepare before insert on profit_centres.payment_approval_decisions
  for each row execute function profit_centres.prepare_payment_decision();
create trigger payment_decisions_append_only before update or delete on profit_centres.payment_approval_decisions
  for each row execute function profit_centres.forbid_change();
create trigger payment_decisions_no_truncate before truncate on profit_centres.payment_approval_decisions
  for each statement execute function profit_centres.forbid_change();

commit;
