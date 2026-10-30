# Runbook: connecting sign-in to Supabase DEV (Phase 1.6B)

**Status: prepared, NOT run.** Written 2026-10-30.
**Target:** Supabase DEV only (`geidi-profit-centres-dev`, `aeltqkgujawyffjttbgv`, ap-southeast-2), never production.
**Operator:** the database owner, with a second person watching.
**Tested on:** disposable PostgreSQL 15.19, 16.15 and 17.11 (`tests/test_db_auth.py`).

## 0. Before starting: stop unless all of these hold

| Gate | Evidence |
|---|---|
| D1 decided: issuer, audience, tenant and JWKS URL written down | [AUTH_DECISIONS.md](AUTH_DECISIONS.md) D1 |
| D4 approved: the `pc_api` login, and its password generated in the vault | Wayne / Sir Nicko, ticket |
| D5 approved: 0012 on DEV | Reil Jake / Sir Nicko, ticket |
| D3 for DEV: which **test** account gets a link, with ticket. No real users | Ticket |
| The commit containing 0012 is on the reviewed branch; the file on disk matches it | `git log -1 -- db/migrations/0012_identity_links.sql` |
| DEV holds no real financial data | §7 of DATABASE.md |

Record the ticket number. Every step below names what to record.

**Stop conditions, at any step:**
- any result differs from what the step expects;
- an error you did not expect;
- a permission prompt was declined.

When one happens, stop. Do not retry or improvise. If 0012 is already applied, roll back (§8); otherwise leave DEV as it is.

## 1. Pre-flight (read-only, SQL editor)

```sql
select max(version) from profit_centres.schema_migrations;                    -- expect 0011
select to_regclass('profit_centres.identity_links');                          -- expect null
select rolname from pg_roles where rolname in ('pc_api', 'profit_centres_gateway');  -- expect no rows
select count(*) from pg_proc p where p.pronamespace = 'profit_centres'::regnamespace
  and not coalesce('search_path=profit_centres, pg_temp' = any(p.proconfig), false);  -- expect 0 (F6)
select login from profit_centres.trusted_claim_logins order by 1;             -- expect authenticator only
select pg_has_role(current_user, 'profit_centres_reader', 'MEMBER WITH ADMIN OPTION');  -- expect true (step 4 grants it)
```

If the last query returns false, step 4's grants must be run by the role that created `profit_centres_reader`. Stop and ask Sir Nicko.

Record: the outputs.

## 2. Apply migration 0012 (needs D5)

1. Open `db/migrations/0012_identity_links.sql` from the reviewed commit.
2. Paste the whole file into the SQL editor and run it once. It has its own `begin`/`commit`.
3. Check it ran: the editor shows success, with no rows.

If you use the Supabase `apply_migration` tool instead, remove the file's own `begin;` and `commit;` lines first; the tool wraps it in its own transaction.

The migration stops by itself if 0012 is already applied, or if a `profit_centres_gateway` role made by hand has a login or privileges.

## 3. Verify 0012 (read-only)

```sql
select version, name from profit_centres.schema_migrations where version = '0012';   -- 1 row
select relrowsecurity, (select count(*) from pg_policy where polrelid = c.oid)
  from pg_class c where c.oid = 'profit_centres.identity_links'::regclass;            -- true, 0
select has_table_privilege(r, 'profit_centres.identity_links', 'select')
  from unnest(array['anon', 'authenticated', 'profit_centres_app', 'profit_centres_reader', 'profit_centres_gateway']) r;  -- all false
select r, has_function_privilege(r, 'profit_centres.resolve_identity(text,text)', 'execute')
  from unnest(array['anon', 'authenticated', 'profit_centres_reader', 'profit_centres_gateway']) r;  -- only gateway true
select count(*) from pg_proc p where p.pronamespace = 'profit_centres'::regnamespace
  and not coalesce('search_path=profit_centres, pg_temp' = any(p.proconfig), false);   -- 0
```

Then run the Security Advisor. The only new item should be INFO, "RLS enabled, no policy" on `identity_links`. That is intentional, the same as `trusted_claim_logins`.

Record: the outputs and an advisor screenshot.

## 4. Create the gateway login (needs D4)

Use psql as the owner, not the SQL editor, so the password is never in a script or the query history:

```sql
create role pc_api login noinherit connection limit 10;
\password pc_api
-- paste the vault value at the prompt; psql sends only its hash
alter role pc_api set statement_timeout = '15s';
alter role pc_api set default_transaction_read_only = on;
grant profit_centres_gateway, profit_centres_reader to pc_api;
insert into profit_centres.trusted_claim_logins (login, note)
values ('pc_api', 'Profit Centres API gateway, <ticket>');
```

Verify (read-only):

```sql
select rolsuper, rolbypassrls, rolinherit, rolcreaterole, rolcreatedb from pg_roles where rolname = 'pc_api';  -- all false
select pg_has_role('pc_api', 'profit_centres_app', 'MEMBER');                     -- false
select exists (select 1 from pg_class c where c.relnamespace = 'profit_centres'::regnamespace
  and has_table_privilege('pc_api', c.oid, 'select'));                           -- false: nothing until a request sets a role
```

**Connection string** (kept only in the server's secret store):
- Use the **session pooler** host from Dashboard → Connect, port **5432**, user `pc_api.aeltqkgujawyffjttbgv`, with `sslmode=verify-full` and Supabase's CA certificate. *To confirm on the day:* the pooler's user format for a custom login is from Supabase's documentation and was not tried on this project. If it fails, stop; do not fall back to the `postgres` login.
- Do not use the transaction pooler (6543). The code's prepared statements are not compatible with it.

Record: the verify outputs. Never record the password or the connection string.

## 5. Link one test identity (needs D3, test account only)

Get the test account's exact `iss` and `sub`:
1. Get one token for the test account.
2. Decode it locally, for example `python -c "import jwt,sys; print(jwt.decode(sys.argv[1], options={'verify_signature': False}))" <token>`.
3. Never paste the token into chat, a ticket or git.

Then, as the owner:

```sql
insert into profit_centres.identity_links (issuer, subject, actor, note)
values ('<iss exactly>', '<sub>', '<test-account-upn, lowercase>', 'DEV smoke test, <ticket>');
```

Record: the row's `id`, `created_by` and `created_at`.

## 6. Smoke tests (read-only, from the operator's machine)

```sh
pip install -e ".[auth,db]"
export PROFIT_CENTRES_AUTH_ISSUER=...  PROFIT_CENTRES_AUTH_AUDIENCE=...  PROFIT_CENTRES_AUTH_JWKS_URL=...
export PROFIT_CENTRES_AUTH_TENANT_ID=...   # Entra only
export PROFIT_CENTRES_GATEWAY_DATABASE_URL=...   # from the secret store
python -m profit_centres serve-api           # 127.0.0.1:8780
```

In a second terminal, with `TOKEN` set from the secret store or the sign-in helper (never echoed):

| # | Request | Expect |
|---|---|---|
| S1 | `curl -s localhost:8780/api/v1/whoami` (no token) | 401 |
| S2 | the same with a tampered token: `$TOKEN` with one character of its middle part changed | 401 |
| S3 | `curl -s -H "Authorization: Bearer $TOKEN" localhost:8780/api/v1/whoami` | 200, the test UPN, `roles: []` |
| S4 | `…/expense-summary?period=2026-10` | 403 (no role) |
| S5 | `…/whoami` with `POST` | 405 |
| S6 | MCP: `PROFIT_CENTRES_MCP_TOKEN_FILE=<file> python -m profit_centres mcp`, then send `initialize`, `tools/list` and a `whoami` tool call | four read-only tools; the test UPN |
| S7 | Owner revokes the link: `update profit_centres.identity_links set revoked_at = now() where id = '<id>';` then repeat S3 | 403 on the next call |

Optional, only with Finance's agreement: give the test actor the `reviewer` role, re-run S4 (expect 200 with empty totals, since DEV has no data), then revoke the role.

Stop the server with Ctrl+C. Record: each status code. Leave out bodies with personal details.

## 7. After the smoke test

- Keep the revoked link: links are never deleted.
- Decide whether `pc_api` stays (the API continues on DEV) or goes (§8, steps 1–3 only).
- Update DATABASE.md §7 with the date, the ticket and "0001–0012 applied".

## 8. Rollback

Use this if any step fails after 0012 is applied, or if D5 is withdrawn.

1. Stop every API and MCP process that uses `pc_api`.
2. `delete from profit_centres.trusted_claim_logins where login = 'pc_api';`
3. `drop role pc_api;` If it reports dependants, run `revoke profit_centres_gateway, profit_centres_reader from pc_api;` first.
4. Run `db/rollback/0012_identity_links.sql` from the same commit, whole, in the SQL editor.
   - It refuses to run while a trusted gateway login remains.
   - It drops `resolve_identity`, `identity_links` and the guard function.
   - It removes the gateway role's schema access and the `0012` ledger row.
   - It leaves the `profit_centres_gateway` role in place: NOLOGIN, with no access.
   - It keeps the audit history.
5. Re-run the step 1 pre-flight queries. Expect the same results as before step 2, except that the `profit_centres_gateway` role still exists.

The rollback was tested on PostgreSQL 15, 16 and 17, including re-applying 0012 afterwards.
