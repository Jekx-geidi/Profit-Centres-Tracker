-- Roll back 0012 identity links. Owner only, and only by an approved runbook step
-- (docs/AUTH_DEV_RUNBOOK.md, Rollback). Not a migration: db.migration_files() never reads it.
--
-- Before this file: stop the API and MCP, remove the gateway login from trusted_claim_logins
-- and drop it. This file refuses to run while a trusted login is still a gateway member.
-- audit_events keeps the identity_links history (append-only by design).
-- Re-applying db/migrations/0012_identity_links.sql afterwards restores the schema, not the links.

begin;

do $$
begin
  if not exists (select 1 from profit_centres.schema_migrations where version = '0012') then
    raise exception '0012 is not applied; nothing to roll back';
  end if;
  -- Roles are cluster-wide, trust is per database: what matters here is a trusted gateway login.
  if exists (select 1 from profit_centres.trusted_claim_logins t join pg_roles r on r.rolname = t.login
             where pg_has_role(r.oid, 'profit_centres_gateway', 'MEMBER')) then
    raise exception 'a gateway login is still in trusted_claim_logins: stop the API, remove that row and drop the login first';
  end if;
end $$;

drop function profit_centres.resolve_identity(text, text);
drop table profit_centres.identity_links;
drop function profit_centres.guard_identity_link_update();
revoke usage on schema profit_centres from profit_centres_gateway;
-- The role is cluster-wide, so it is left in place: NOLOGIN, no members, no privileges here.
-- Re-applying 0012 adopts it. Drop it by hand only if no other database uses it.
delete from profit_centres.schema_migrations where version = '0012';

commit;
