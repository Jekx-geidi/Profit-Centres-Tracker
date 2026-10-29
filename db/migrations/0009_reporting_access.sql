-- 0009 Read-only reporting access (Phase 1.5C).

begin;
select profit_centres.begin_migration('0009', 'reporting access');

-- Fix for 0005: a view runs with its owner's rights by default, and the owner is not subject
-- to RLS, so effective_cost_decisions showed every decision to anyone who could select from
-- it, including users with no role. security_invoker (PostgreSQL 15+) applies the caller's RLS.
alter view profit_centres.effective_cost_decisions set (security_invoker = true);

-- A group role for reporting logins: SELECT and read-only functions, nothing else. RLS
-- still decides which rows each login sees, through its user_roles entry. A login in this
-- role cannot write, whatever the client does.
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'profit_centres_reader') then
    create role profit_centres_reader nologin;
  end if;
end $$;

grant usage on schema profit_centres to profit_centres_reader;
grant select on all tables in schema profit_centres to profit_centres_reader;
grant execute on function profit_centres.current_actor(), profit_centres.has_role(text), profit_centres.has_any_role(),
  profit_centres.is_actor(text), profit_centres.accountable_owner(uuid), profit_centres.rule_covers(uuid, uuid, text),
  profit_centres.verify_cost_decision_chain() to profit_centres_reader;

do $$
begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke all on all tables in schema profit_centres from anon';
  end if;
end $$;

commit;
