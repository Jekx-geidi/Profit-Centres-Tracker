-- 0011 Function search path hardening (Supabase Security Advisor lint 0011,
-- function_search_path_mutable). See docs/DATABASE.md §12.
--
-- The SECURITY DEFINER functions already pin search_path (0001, 0005, 0008, 0010). The 20
-- below run with the caller's rights and resolved names through the caller's search_path.
-- Each was checked before pinning: every table, type and Profit Centres function it uses is
-- written profit_centres.<name>, and every unqualified name is a pg_catalog built-in (lower,
-- now, to_jsonb, jsonb_*, sha256, encode, convert_to, to_char, hashtext, pg_advisory_xact_lock,
-- sum, max, lag, left). pg_catalog is always searched first, so pinning changes no resolution
-- today; it stops a caller's search_path or temporary objects from changing one later.
-- pg_temp is listed last so a temporary object can never shadow a real one.
--
-- Cost: a function with SET cannot be inlined by the planner, and the setting is applied on each
-- call. is_actor and rule_covers run inside RLS policies, once per row; acceptable at Profit
-- Centres' volumes, and the price of a fixed resolution.

begin;
select profit_centres.begin_migration('0011', 'function search path hardening');

-- 0010 creates stamp_actor() and guard_role_update(), which are pinned below.
do $$
begin
  if not exists (select 1 from profit_centres.schema_migrations where version = '0010') then
    raise exception '0011 needs migration 0010 first: apply 0010_security_hardening.sql, then this file';
  end if;
end $$;

-- Identity and coverage helpers (called from RLS policies and triggers)
alter function profit_centres.is_actor(text) set search_path = profit_centres, pg_temp;
alter function profit_centres.accountable_owner(uuid) set search_path = profit_centres, pg_temp;
alter function profit_centres.rule_covers(uuid, uuid, text) set search_path = profit_centres, pg_temp;

-- Hash chain: the hash input names every built-in it uses; pinning cannot change a hash
alter function profit_centres.cost_decision_hash(profit_centres.cost_approval_decisions)
  set search_path = profit_centres, pg_temp;
alter function profit_centres.verify_cost_decision_chain() set search_path = profit_centres, pg_temp;

-- Loaders (called by the pipeline login)
alter function profit_centres.load_expense_line(uuid, jsonb) set search_path = profit_centres, pg_temp;
alter function profit_centres.record_evidence(uuid, jsonb) set search_path = profit_centres, pg_temp;
alter function profit_centres.raise_exception_once(uuid, jsonb) set search_path = profit_centres, pg_temp;

-- Trigger functions
alter function profit_centres.forbid_change() set search_path = profit_centres, pg_temp;
alter function profit_centres.stamp_actor() set search_path = profit_centres, pg_temp;
alter function profit_centres.guard_role_update() set search_path = profit_centres, pg_temp;
alter function profit_centres.guard_run_update() set search_path = profit_centres, pg_temp;
alter function profit_centres.guard_run_input() set search_path = profit_centres, pg_temp;
alter function profit_centres.guard_exception_update() set search_path = profit_centres, pg_temp;
alter function profit_centres.guard_rule_update() set search_path = profit_centres, pg_temp;
alter function profit_centres.guard_link_decision() set search_path = profit_centres, pg_temp;
alter function profit_centres.guard_allocation_line() set search_path = profit_centres, pg_temp;
alter function profit_centres.check_allocation_total() set search_path = profit_centres, pg_temp;
alter function profit_centres.prepare_payment_decision() set search_path = profit_centres, pg_temp;

-- Migration ledger helper (called only by the migration owner)
alter function profit_centres.begin_migration(text, text) set search_path = profit_centres, pg_temp;

-- Refuse to finish if any function in the schema still resolves names through the caller.
do $$
declare
  v_unpinned text;
begin
  select string_agg(p.oid::regprocedure::text, ', ' order by p.proname) into v_unpinned
  from pg_proc p
  where p.pronamespace = 'profit_centres'::regnamespace
    and not exists (select 1 from unnest(coalesce(p.proconfig, '{}')) as c(setting)
                    where c.setting = 'search_path=profit_centres, pg_temp');
  if v_unpinned is not null then
    raise exception 'functions without a pinned search_path: %', v_unpinned;
  end if;
end $$;

-- ALTER FUNCTION does not change privileges; kept so no migration can leave PUBLIC execute behind.
revoke all on all functions in schema profit_centres from public;

commit;
