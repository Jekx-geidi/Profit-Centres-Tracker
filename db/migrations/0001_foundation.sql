-- 0001 Foundation: schema, migration ledger, roles, identity helpers, audit log.
--
-- Profit Centres keeps its own records in schema profit_centres. It holds no
-- WTW/Fiscus, Wise or bank transaction data: only references to them.
-- Plain PostgreSQL 15+. Supabase-specific grants are applied in 0007 only if
-- Supabase's roles exist. See docs/DATABASE.md.

begin;

create schema profit_centres;
revoke all on schema profit_centres from public;
comment on schema profit_centres is
  'Profit Centres-owned records: owners, cost approvals, allocations, links, exceptions, runs. No source transaction storage.';

create table profit_centres.schema_migrations (
  version    text primary key check (version ~ '^[0-9]{4}$'),
  name       text not null,
  applied_at timestamptz not null default now(),
  applied_by text not null default session_user
);

-- Called first in every later migration: refuses to apply one twice.
create function profit_centres.begin_migration(p_version text, p_name text) returns void
language plpgsql as $$
begin
  if exists (select 1 from profit_centres.schema_migrations where version = p_version) then
    raise exception 'migration % already applied', p_version;
  end if;
  insert into profit_centres.schema_migrations (version, name) values (p_version, p_name);
end $$;

-- One group role carries every table privilege. Row access is decided by RLS.
-- On Supabase, 0007 grants it to `authenticated`; `anon` gets nothing.
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'profit_centres_app') then
    create role profit_centres_app nologin;
  end if;
end $$;

-- Who is acting: the email claim when PostgREST/Supabase sets request.jwt.claims,
-- otherwise the database login (e.g. a pipeline service login). Lower-cased.
create function profit_centres.current_actor() returns text
language sql stable as $$
  select lower(coalesce(
    nullif(nullif(current_setting('request.jwt.claims', true), '')::jsonb ->> 'email', ''),
    session_user::text))
$$;

-- Application roles, kept in the app's own table (as Fiscus does; geidi-auth rule 9).
-- PROPOSED: Finance has not confirmed these boundaries.
create table profit_centres.user_roles (
  id         uuid primary key default gen_random_uuid(),
  actor      text not null check (actor = lower(actor)
                                  and (actor ~ '^[^@\s]+@[^@\s]+\.[^@\s]+$' or actor ~ '^[a-z_][a-z0-9_]*$')),
  role       text not null check (role in ('reviewer', 'cost_owner', 'finance', 'payment_approver', 'admin', 'pipeline')),
  granted_by text not null default profit_centres.current_actor(),
  granted_at timestamptz not null default now(),
  revoked_by text,
  revoked_at timestamptz,
  check ((revoked_at is null) = (revoked_by is null))
);
create unique index user_roles_active on profit_centres.user_roles (actor, role) where revoked_at is null;
comment on table profit_centres.user_roles is
  'Proposed application roles. reviewer reads; cost_owner records own cost decisions and rules; finance keeps registers; '
  'payment_approver records payment decisions only; admin manages roles only; pipeline loads runs and references.';

-- SECURITY DEFINER so RLS policies can ask without exposing user_roles. Owner = migration role.
create function profit_centres.has_role(p_role text) returns boolean
language sql stable security definer set search_path = profit_centres, pg_temp as $$
  select exists (select 1 from profit_centres.user_roles
                 where actor = profit_centres.current_actor() and role = p_role and revoked_at is null)
$$;

create function profit_centres.has_any_role() returns boolean
language sql stable security definer set search_path = profit_centres, pg_temp as $$
  select exists (select 1 from profit_centres.user_roles
                 where actor = profit_centres.current_actor() and revoked_at is null)
$$;

-- No two rows for the same key may be in force on the same day. A trigger rather than an
-- exclusion constraint, so no extension (btree_gist) is needed. The advisory lock on the key
-- stops two concurrent inserts from both passing the check.
create function profit_centres.assert_no_overlap(
  p_table text, p_key text, p_key_sql text, p_id uuid, p_from date, p_to date) returns void
language plpgsql security definer set search_path = profit_centres, pg_temp as $$  -- sees every row, whatever RLS shows the caller
declare
  v_clash uuid;
begin
  perform pg_advisory_xact_lock(hashtext(p_table || '|' || p_key));
  execute format(
    'select id from profit_centres.%I where %s = $1 and id <> $2 '
    'and daterange(effective_from, effective_to, ''[]'') && daterange($3, $4, ''[]'') limit 1', p_table, p_key_sql)
    into v_clash using p_key, p_id, p_from, p_to;
  if v_clash is not null then
    raise exception 'overlapping period in %: % is already in force (row %)', p_table, p_key, v_clash
      using errcode = 'exclusion_violation';
  end if;
end $$;

-- Append-only guard: attached BEFORE UPDATE/DELETE (row) and BEFORE TRUNCATE (statement).
create function profit_centres.forbid_change() returns trigger
language plpgsql as $$
begin
  raise exception '% on %.% is not allowed: the table is append-only', tg_op, tg_table_schema, tg_table_name
    using errcode = 'insufficient_privilege';
end $$;

create table profit_centres.audit_events (
  id          uuid primary key default gen_random_uuid(),
  seq         bigint generated always as identity unique,
  occurred_at timestamptz not null default now(),
  actor       text not null,
  action      text not null check (action in ('INSERT', 'UPDATE', 'DELETE')),
  table_name  text not null,
  record_id   uuid,
  before      jsonb,
  after       jsonb
);
comment on table profit_centres.audit_events is 'Every change to a Profit Centres register. Append-only; written only by trigger.';

create trigger audit_events_append_only before update or delete on profit_centres.audit_events
  for each row execute function profit_centres.forbid_change();
create trigger audit_events_no_truncate before truncate on profit_centres.audit_events
  for each statement execute function profit_centres.forbid_change();

-- Writes the audit row as the function owner, so callers need no privilege on audit_events.
create function profit_centres.audit_row() returns trigger
language plpgsql security definer set search_path = profit_centres, pg_temp as $$
declare
  v_id uuid;
begin
  if tg_op = 'DELETE' then v_id := old.id; else v_id := new.id; end if;
  insert into profit_centres.audit_events (actor, action, table_name, record_id, before, after)
  values (profit_centres.current_actor(), tg_op, tg_table_name, v_id,
          case when tg_op <> 'INSERT' then to_jsonb(old) end,
          case when tg_op <> 'DELETE' then to_jsonb(new) end);
  return null;
end $$;

revoke all on all functions in schema profit_centres from public;

insert into profit_centres.schema_migrations (version, name) values ('0001', 'foundation');

commit;
