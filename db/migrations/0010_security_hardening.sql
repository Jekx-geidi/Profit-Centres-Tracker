-- 0010 Security hardening (Phase 1.5D audit). Each fix was reproduced first; the
-- findings are in docs/DATABASE.md §11 and covered by tests/test_db_security.py.

begin;
select profit_centres.begin_migration('0010', 'security hardening');

-- F1 (high) Identity spoofing. current_actor() trusted request.jwt.claims from any session,
-- so any direct login could set its own claim and act as any user (record cost decisions as
-- an owner, read Finance-only evidence). Claims are now trusted only from the gateway login
-- that verifies JWTs (Supabase/PostgREST: `authenticator`). Every other session is its login.
create table profit_centres.trusted_claim_logins (
  login text primary key check (login = lower(login)),
  note  text not null
);
alter table profit_centres.trusted_claim_logins enable row level security;  -- no policy, no grant: owner only
insert into profit_centres.trusted_claim_logins (login, note) values
  ('authenticator', 'Supabase/PostgREST: verifies the JWT, then sets request.jwt.claims for the request');

create or replace function profit_centres.current_actor() returns text
language sql stable security definer set search_path = profit_centres, pg_temp as $$
  select lower(case
    when exists (select 1 from profit_centres.trusted_claim_logins where login = lower(session_user::text))
      then coalesce(nullif(nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'email', ''), session_user::text)
    else session_user::text
  end)
$$;

-- F2 (high) Provenance forgery and four-eyes bypass. Who-columns had a default but accepted any
-- client value: a Finance user could propose a link "as" a colleague and then verify it
-- themselves. The database now always writes the real actor.
create function profit_centres.stamp_actor() returns trigger
language plpgsql as $$
begin
  new := jsonb_populate_record(new, jsonb_build_object(tg_argv[0], profit_centres.current_actor()));
  return new;
end $$;

do $$
declare
  target record;
begin
  for target in select * from (values
      ('user_roles', 'granted_by'), ('legal_entities', 'created_by'), ('cost_centres', 'created_by'),
      ('business_unit_mappings', 'created_by'), ('source_account_entities', 'created_by'),
      ('ownership_assignments', 'assigned_by'), ('cost_approval_rules', 'created_by'),
      ('processing_runs', 'operator'), ('financial_exceptions', 'raised_by'), ('settlement_links', 'proposed_by'),
      ('revenue_evidence_links', 'proposed_by'), ('cost_allocations', 'created_by')) as t(tbl, col)
  loop
    execute format('create trigger %I before insert on profit_centres.%I for each row '
                   'execute function profit_centres.stamp_actor(%L)', target.tbl || '_stamp_actor', target.tbl, target.col);
  end loop;
end $$;

-- F3 (medium) Role escalation by an administrator.
-- (a) An admin could clear revoked_at and so re-activate any revoked role: a role row can now
--     only be revoked, once, by the real actor.
create function profit_centres.guard_role_update() returns trigger
language plpgsql as $$
begin
  if old.revoked_at is not null then
    raise exception 'role % for % is already revoked; grant a new one', old.role, old.actor
      using errcode = 'insufficient_privilege';
  end if;
  if new.revoked_at is null then
    raise exception 'a role can only be revoked' using errcode = 'insufficient_privilege';
  end if;
  if (to_jsonb(new) - array['revoked_at', 'revoked_by']) is distinct from (to_jsonb(old) - array['revoked_at', 'revoked_by']) then
    raise exception 'only the revocation of a role may change' using errcode = 'insufficient_privilege';
  end if;
  new.revoked_by := profit_centres.current_actor();
  new.revoked_at := now();
  return new;
end $$;
create trigger user_roles_guard before update on profit_centres.user_roles
  for each row execute function profit_centres.guard_role_update();
create trigger user_roles_no_delete before delete on profit_centres.user_roles
  for each row execute function profit_centres.forbid_change();

-- (b) An admin could grant finance, payment_approver, admin or pipeline to any other account,
--     including one they control. Through the app an admin may now grant only reviewer and
--     cost_owner; the powerful roles are granted by the database owner, a recorded change.
drop policy grant_role on profit_centres.user_roles;
create policy grant_role on profit_centres.user_roles for insert
  with check (profit_centres.has_role('admin') and not profit_centres.is_actor(actor)
              and role in ('reviewer', 'cost_owner'));

-- F4 (medium) Admins read source account labels through the audit log. Admins cannot read
-- evidence_references or source_account_entities, but their before/after rows were in
-- audit_events. Those audit rows are now Finance-only.
drop policy read on profit_centres.audit_events;
create policy read on profit_centres.audit_events for select
  using (profit_centres.has_role('finance')
         or (profit_centres.has_role('admin') and table_name not in ('evidence_references', 'source_account_entities')));

-- F5 (low) Functions created after 0001 kept PostgreSQL's default EXECUTE for PUBLIC. None was
-- exploitable (the schema has no USAGE for PUBLIC, and trigger functions cannot be called
-- directly), but nothing should rely on that. Revoke, and grant what each role actually calls.
-- The PUBLIC default cannot be removed per schema (ALTER DEFAULT PRIVILEGES IN SCHEMA cannot
-- revoke it), and a global revoke would also change every other application's functions in a
-- shared database. So every migration that creates a function ends with this same revoke,
-- and tests/test_db_static.py and tests/test_db_security.py enforce it.
revoke all on all functions in schema profit_centres from public;
grant execute on function profit_centres.cost_decision_hash(profit_centres.cost_approval_decisions)
  to profit_centres_app, profit_centres_reader;  -- verify_cost_decision_chain runs as the caller

commit;
