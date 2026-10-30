# Profit Centres: authentication and authorization (Phase 1.6B)

**Status:** 2026-10-30, after the Phase 1.6B.2 integration-readiness audit (§11). A local, tested foundation. **Not deployed, not connected to any identity provider, and not applied to Supabase DEV.** Migration 0012 exists only in this repository. The decisions are written up for their owners in [AUTH_DECISIONS.md](AUTH_DECISIONS.md); the DEV steps, prepared but not run, are in [AUTH_DEV_RUNBOOK.md](AUTH_DEV_RUNBOOK.md). No real user, token or financial record was used: every test uses throwaway signing keys and the synthetic seed.

## 1. Discovery (read-only)

| Question | Finding | Evidence |
|---|---|---|
| Who is the actor in the database today? | `current_actor()` (0010): the JWT `email` claim, but only when the session's login is in `trusted_claim_logins` (`authenticator`); otherwise the login name | 0010; `test_db_security.py` |
| Where do application roles live? | `profit_centres.user_roles`, append-only revocation, admins grant only reviewer and cost_owner (0010) | 0001, 0007, 0010 |
| Is `profit_centres` exposed through the Supabase Data API? | **No.** The REST endpoint answers `406 PGRST106 Invalid schema: profit_centres`; exposed schemas are `public, graphql_public` only | Probe with the publishable key on 2026-10-30; no data read |
| State of Supabase DEV | 0001–0011 applied; F1–F6 fixed; no data, no app connection, no roles granted | DATABASE.md §7 |
| Fiscus/WTW authentication | From our notes only: Microsoft sign-in, roles in Fiscus's own table (Admin, Owner, Reviewer, Member), an MCP with interactive sign-in. **No Fiscus code was available locally**, so none of this is verified | WTW_FISCUS_INTEGRATION.md; FISCUS_INTEGRATION_BOUNDARIES.md |

Two consequences shaped the design:
- **Email is not identity.** An email or UPN can be renamed or reassigned, and Supabase Auth's `email` claim depends on the provider. The stable identity in a token is its issuer and subject.
- **The schema stays off the Data API.** So browsers never talk to the database. A server verifies the user, then queries as its own login.

## 2. Trust boundaries

```
 browser / MCP client          backend (this code)                          PostgreSQL
 ───────────────────           ─────────────────────────────────            ─────────────────────────────
 bearer token  ──────────▶  1 verify token (signature, iss,  ──────────▶  as the gateway login (NOINHERIT):
 (no actor, no role,           aud, exp, nbf, iat, tid,                  2 resolve_identity(iss, sub)
  no DB credentials)           lifetime)                                     → actor, or refuse
                            5 check capability (authz.py)    ◀──────────  3 SET LOCAL ROLE reader;
                            6 run the read operation  ──────────────────▶   claims = actor (this txn only)
                                                                         4 current_actor() must = actor;
                                                                           roles from user_roles, now
                                                                         RLS decides the rows
```

- **Nothing the client sends decides who it is or what it may do.** The actor comes from `identity_links` by (issuer, subject); the roles come from `user_roles`. Operations refuse unknown arguments, so an `actor` or `role` parameter is rejected, never ignored.
- **No database credentials reach a browser.** The gateway login's password stays on the server. Neither the service-role key nor the owner credentials are used at all.
- **Two independent gates.** The capability check (§5) refuses first; row-level security (0007, 0010) still limits the rows of a permitted request.
- **Read-only twice over.** The transaction is `READ ONLY`, and the request role is `profit_centres_reader`, which has no write privilege.
- **Fails closed.** A login that isn't trusted, holds privileges, owns the schema, inherits roles (including a PostgreSQL 16+ grant made `WITH INHERIT TRUE`) or is a member of the write role is refused. So is any request where the database's `current_actor()` disagrees with the resolved actor.

## 3. Token verification (`auth/tokens.py`)

| Check | Rule |
|---|---|
| Algorithm | Allow-list of asymmetric algorithms (default `RS256`). `none` and every `HS*` are refused, which blocks algorithm confusion |
| Key | Looked up by `kid` in the issuer's JWKS (HTTPS only, cached for an hour); the key's algorithm must match the token's. An unknown `kid` refetches the JWKS at most once every 5 minutes, so random kids cannot make the server fetch on every request |
| Signature, issuer, audience | Required to match the configuration exactly |
| `exp`, `iat`, `sub` | Required. Timestamps must be numbers (booleans are refused) |
| Time | Expired, not yet valid (`nbf`) or issued in the future is refused, with a 60-second clock-skew leeway |
| Lifetime | `exp - iat` above the maximum (default 24 h) is refused. The setting itself must be 60 s to 24 h, and the leeway 0 to 300 s |
| Tenant | When `PROFIT_CENTRES_AUTH_TENANT_ID` is set, `tid` must equal it |

Every failure raises the same generic `invalid token`. The specific reason goes to the server log only.

The result is a frozen `VerifiedPrincipal(issuer, subject, …)`. Its email is for display only and is never used for a decision.

## 4. Identity mapping (migration 0012) and sessions (`auth/session.py`)

`profit_centres.identity_links` maps (issuer, subject) to an actor UPN:
- **Owner-only.** RLS is on with no policy and no grant. It's read only through `resolve_identity()`, executable only by `profit_centres_gateway`.
- **Immutable.** A link can be revoked once; it can never be edited, reactivated, deleted or truncated. A correction is a new row. Only one active link per (issuer, subject) is allowed.
- **Audited and stamped.** `created_by` and `revoked_by` are written by the database; every change lands in `audit_events`.

Each request runs in one read-only, repeatable-read transaction, as listed in §2, on its own connection, with a 15-second statement timeout. Every query in a request sees the same snapshot, even if roles change while it runs; the next request sees the change. The role and the claims are set with `SET LOCAL`, so they end with the transaction. Outside a request, the gateway login cannot even reach the schema. A test checks this.

**Revocation is immediate.** Links and roles are read on every request, so revoking either stops the very next call, even with a still-valid token.

## 5. Authorization (`auth/authz.py`)

One capability table serves the API and MCP. It's default-deny: an unknown capability, an unknown role or no matching role is refused.

| Capability | Roles |
|---|---|
| `whoami` | any caller with an active identity link, even with no role yet |
| `read_expense_summary`, `read_open_exceptions` | reviewer, cost_owner, finance, payment_approver, admin |
| `read_own_pending_decisions` | cost_owner (their own lines only: the database's `current_actor()`, never an argument) |

`pipeline` is a machine role and has no interactive capability. Like the database role model, **these boundaries are proposed until Finance confirms them.**

## 6. Configuration and owner set-up (not done anywhere)

Environment variables (names only in `.env.example`):

| Variable | Status |
|---|---|
| `PROFIT_CENTRES_AUTH_ISSUER`, `_AUDIENCE`, `_JWKS_URL` | Required |
| `PROFIT_CENTRES_GATEWAY_DATABASE_URL` | Required |
| `_AUTH_ALGORITHMS`, `_AUTH_TENANT_ID`, `_AUTH_MAX_LIFETIME_SECONDS` | Optional |
| `PROFIT_CENTRES_MCP_ACCESS_TOKEN` or `_MCP_TOKEN_FILE` | MCP only |

If any required setting is missing, nothing starts. The error names the variables, never their values.

Owner steps on a database, **each needing approval (§8)**. The full, checked sequence for DEV is [AUTH_DEV_RUNBOOK.md](AUTH_DEV_RUNBOOK.md):

```sql
-- after migration 0012, in psql as the owner
create role pc_api login noinherit connection limit 10;
\password pc_api   -- the vault value at the prompt: never in a script or the SQL editor history
grant profit_centres_gateway, profit_centres_reader to pc_api;
insert into profit_centres.trusted_claim_logins (login, note) values ('pc_api', '<ticket: Profit Centres API gateway>');
-- one row per person, from a verified identity
insert into profit_centres.identity_links (issuer, subject, actor, note)
values ('<iss exactly>', '<sub>', '<upn>', '<who asked, ticket>');
```

`serve-api` binds to 127.0.0.1 only (anything else is refused), because there is no TLS in this code. It serves each request on its own thread and its own database connection. Any shared deployment needs an approved TLS proxy in front, plus rate limiting and request logging.

## 7. API and MCP

Both call `ReadService.call(token, operation, arguments)`. The order is: verify the token, then validate arguments, then resolve the caller, then check the capability, then run. So an unauthenticated caller learns nothing about arguments.

There are four read-only operations: `whoami`, `expense_summary`, `open_exceptions`, `my_pending_decisions`. Amounts are strings in their own currency, never summed across currencies.

- **HTTP** (`python -m profit_centres serve-api`): GET only, bearer only, JSON only.
  - No cookies (no CSRF surface) and no CORS headers.
  - `Cache-Control: no-store`.
  - Generic errors: 401, 403, 400, 404, 405, 503 and 500.
- **MCP** (`python -m profit_centres mcp`): JSON-RPC 2.0 over stdio, with `initialize`, `ping`, `tools/list` and `tools/call`.
  - Every tool is annotated `readOnlyHint: true`, `destructiveHint: false`.
  - The token is re-read and re-verified on every call, so a token file can be refreshed without restarting.
- **Prototype-data MCP** (`python -m profit_centres mcp-demo`): a separate, sign-in-free server over the website's synthetic dataset (`prototype/data/synthetic.json`), with nine read-only tools (overview, expense summary and lines, line detail, exceptions, cost decisions, card and bank activity, reference data). It refuses any file not marked `synthetic` or naming anyone outside `example.test`, so it can never serve real data; real data only ever goes through the authenticated `mcp` above.
- **No write tools.** Registering a write operation raises an error, and so does building the MCP server over one. Adding writes needs approval and a separate design: the app role, four-eyes rules, and audit of the calling agent.

## 8. Decisions needed

| # | Decision | Who |
|---|---|---|
| D1 | **Token issuer.** Entra ID access tokens for a Profit Centres API app registration, or Supabase Auth (with Entra as its provider)? The code supports either through configuration | Sir Nicko, Wayne |
| D2 | **Shared identity with Fiscus.** One sign-in and one app registration for both, or separate? Does Fiscus's "Owner" relate to the cost owner? (FISCUS_INTEGRATION_BOUNDARIES Q3) | Sir Nicko |
| D3 | **Who may create identity links**, and from what evidence (an Entra object ID check, a ticket). Owner-only for now | Finance, Wayne |
| D4 | **Approving the gateway login** `pc_api` in `trusted_claim_logins` on any shared database, and where its secret lives | Wayne, Sir Nicko |
| D5 | **Applying 0012 to Supabase DEV** | Reil Jake, with Sir Nicko |
| D6 | **The capability table in §5**, especially what reviewers and payment approvers may read | Finance (Suzyn), Paul |
| D7 | **MCP for agents.** Interactive per-user tokens (as Fiscus does), or a service identity with its own link and a narrow role? How are tokens refreshed? | Sir Nicko |
| D8 | **Hosting and TLS** for the API, and whether it sits behind Janus or Octelium | Wayne |

Each decision's options, recommendation and what it blocks are in [AUTH_DECISIONS.md](AUTH_DECISIONS.md).

## 9. Tests

| Suite | Count | Covers |
|---|---|---|
| `test_auth_tokens.py` | 37 | Every token check, including tampering, `alg: none`, HS256-with-the-public-key, unknown and mismatched keys, clock skew and malformed input |
| `test_auth_offline.py` | 45 | Capability matrix and default deny; argument validation (actor injection, SQL-like strings, booleans); write operations refused; HTTP status codes, headers, no CORS or cookies, generic errors; MCP handshake, read-only annotations, protocol errors, no token means nothing read; configuration fails closed |
| `test_db_auth.py` | 19 | End to end, see below |

The 19 end-to-end tests use a disposable database and real signed tokens:
- the actor comes from the link, not the email;
- unlinked, revoked and other-issuer identities are refused;
- a bad token opens no connection;
- per-role capabilities hold, and cost owners see only their own lines;
- revoking a role or link takes effect on the next call;
- untrusted, privileged and inheriting logins are refused;
- the session is read-only and leaves nothing on the connection;
- the gateway alone can neither assert an identity nor read links;
- links are immutable and audited;
- HTTP and MCP reach the same decisions;
- concurrent requests from different people never mix actors or rows;
- a request keeps one snapshot while a role is revoked mid-request, and the next request is refused;
- a gateway login that could write, or holds privileges through a 16+ inheriting grant, is refused;
- the real threaded HTTP server over a socket, with concurrent clients;
- a full MCP session: handshake, tool list, calls, injected arguments, unknown tool, expired token;
- the 0012 rollback refuses while a trusted gateway remains, then removes 0012 cleanly and 0012 re-applies.

The whole suite (505 tests, 147 of them against the database, including all F1–F6 regressions) passed on PostgreSQL 15.19, 16.15 and 17.11 on 2026-10-30. On 15, one test is skipped: per-grant `INHERIT` does not exist before 16. CI runs 15, 16 and 17.

## 10. Remaining risks

- Whoever holds the gateway login's password can act as any linked user, as with `authenticator` today. It belongs in a vault and should be rotated.
- The JWKS is fetched over HTTPS and trusted as published. A compromised identity provider is out of scope.
- A stolen access token works until it expires. Keep token lifetimes short (D1) and serve only over TLS.
- There is no rate limiting or brute-force protection in this code. It belongs in the proxy (D8).
- The capability table and RLS policies are proposals until Finance confirms them (D6).
- The built-in server is the standard library's. It is fine on loopback behind a proxy, not as an internet-facing server (D8).
- Entra's `sub` is per app registration. If Profit Centres and Fiscus use different registrations, the same person has a different `sub` in each, so links are per registration (D2).
- Identity-link history stays in `audit_events` after a rollback, by design. It holds subjects, which are pseudonymous identifiers, not names.

## 11. Phase 1.6B.2 audit (2026-10-30)

Everything below was found by reading the code and then tested; each fix has a test.

| # | Finding | Severity | Fix |
|---|---|---|---|
| A1 | On PostgreSQL 16+, inheritance is per grant. A login created NOINHERIT could still be granted the reader role `WITH INHERIT TRUE` and read outside a request; the `rolinherit` check alone missed it | Medium | The session also refuses a login holding any table privilege before a role is set (`has_table_privilege(session_user, …)` counts inherited grants) |
| A2 | A gateway login that was also a member of the write role was not refused. The request role still could not write, but the login could `SET ROLE` to it | Medium | Refused at session start |
| A3 | An unknown `kid` made PyJWT refetch the JWKS on every request, before any signature check: an unauthenticated way to make the server send outbound requests | Medium | At most one refetch per 5 minutes; refused from the cache otherwise |
| A4 | No statement timeout: one slow query could hold a connection indefinitely | Low | 15 s per request, `SET LOCAL` |
| A5 | 0012 adopted an existing `profit_centres_gateway` role without checking it. One made by hand with LOGIN or privileges would have been trusted | Low | 0012 refuses such a role |
| A6 | The API server was single-threaded: one slow client blocked everyone | Low | One thread per request; each already had its own connection |
| A7 | `limit=²` reached `int()` and returned 500 instead of 400 (`"²".isdigit()` is true) | Low | ASCII digits only |
| A8 | Unsafe policy values (zero or week-long lifetimes, large leeway) were accepted from configuration | Low | Refused at start |
| A9 | 0012 had no rollback | Gap | `db/rollback/0012_identity_links.sql`, tested |

Reviewed and kept:
- Tokens: PyJWT ≥ 2.10.1 avoids CVE-2024-53861 (partial issuer match in 2.10.0); exact issuer and audience; asymmetric only.
- 0012: RLS on with no policy, no table grant, revoke-once, no delete or truncate, audited, `resolve_identity` pinned and gateway-only. Owner-created links are by design until D3.
- Sessions: `SET LOCAL` only, connection always closed, actor cross-checked against `current_actor()`, `READ ONLY` transaction as a second write barrier.
- MCP: notifications never answered, batches refused, write tools impossible to register.
