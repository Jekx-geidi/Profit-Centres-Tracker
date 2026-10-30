-- 0012 Identity links (Phase 1.6B): a verified sign-in identity → a Profit Centres actor.
-- See docs/AUTH.md.
--
-- A token's email can be renamed or reassigned; its issuer and subject cannot. The API and
-- MCP backend therefore never take the actor from an email claim or from the client: it
-- verifies the token, then looks up (issuer, subject) here. No link, no access.
--
-- Links are immutable. A link can be revoked once (a leaver, a wrong link) and never edited,
-- reactivated or deleted; a correction is a new row. Only the database owner creates links:
-- who may do so in the application is a decision for Finance (docs/AUTH.md §8).
-- The backend reads links only through resolve_identity(), never the table.

begin;
select profit_centres.begin_migration('0012', 'identity links');

create table profit_centres.identity_links (
  id         uuid primary key default gen_random_uuid(),
  issuer     text not null check (issuer ~ '^https://[^\s]+$'),       -- the token's iss, exactly
  subject    text not null check (length(subject) between 1 and 255), -- the token's sub (Entra: oid via sub)
  actor      text not null check (actor = lower(actor) and actor ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$'),
  note       text not null check (length(trim(note)) > 0),            -- evidence: who asked, ticket
  created_by text not null,
  created_at timestamptz not null default now(),
  revoked_by text,
  revoked_at timestamptz,
  check ((revoked_at is null) = (revoked_by is null))
);
create unique index identity_links_active on profit_centres.identity_links (issuer, subject) where revoked_at is null;
comment on table profit_centres.identity_links is
  'Verified identity (issuer, subject) → actor UPN. Owner-only; read through resolve_identity(). Revocable once, never edited.';

create trigger identity_links_stamp_actor before insert on profit_centres.identity_links
  for each row execute function profit_centres.stamp_actor('created_by');

create function profit_centres.guard_identity_link_update() returns trigger
language plpgsql set search_path = profit_centres, pg_temp as $$
begin
  if old.revoked_at is not null then
    raise exception 'identity link % is already revoked; create a new one', old.id using errcode = 'insufficient_privilege';
  end if;
  if new.revoked_at is null then
    raise exception 'an identity link can only be revoked' using errcode = 'insufficient_privilege';
  end if;
  if (to_jsonb(new) - array['revoked_at', 'revoked_by']) is distinct from (to_jsonb(old) - array['revoked_at', 'revoked_by']) then
    raise exception 'only the revocation of an identity link may change' using errcode = 'insufficient_privilege';
  end if;
  new.revoked_by := profit_centres.current_actor();
  new.revoked_at := now();
  return new;
end $$;
create trigger identity_links_guard before update on profit_centres.identity_links
  for each row execute function profit_centres.guard_identity_link_update();
create trigger identity_links_no_delete before delete on profit_centres.identity_links
  for each row execute function profit_centres.forbid_change();
create trigger identity_links_no_truncate before truncate on profit_centres.identity_links
  for each statement execute function profit_centres.forbid_change();
create trigger identity_links_audit after insert or update on profit_centres.identity_links
  for each row execute function profit_centres.audit_row();

-- RLS on, no policy, no table grant: only the owner touches the table.
alter table profit_centres.identity_links enable row level security;

-- The backend's group role. Its login must also be listed in trusted_claim_logins (an owner
-- step, docs/AUTH.md §6) and be a NOINHERIT member of profit_centres_reader.
-- A role of that name made by hand is refused, not adopted, if it can log in or holds privileges.
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'profit_centres_gateway') then
    create role profit_centres_gateway nologin;
  elsif exists (select 1 from pg_roles where rolname = 'profit_centres_gateway'
                and (rolcanlogin or rolsuper or rolbypassrls or rolcreaterole or rolcreatedb or rolreplication)) then
    raise exception 'role profit_centres_gateway already exists with login or privileges; drop or fix it first';
  end if;
end $$;
grant usage on schema profit_centres to profit_centres_gateway;

-- The actor for a verified identity, or null. Owner rights so the table stays unreadable.
create function profit_centres.resolve_identity(p_issuer text, p_subject text) returns text
language sql stable security definer set search_path = profit_centres, pg_temp as $$
  select actor from profit_centres.identity_links
  where issuer = p_issuer and subject = p_subject and revoked_at is null
$$;

revoke all on all functions in schema profit_centres from public;
grant execute on function profit_centres.resolve_identity(text, text) to profit_centres_gateway;

commit;
