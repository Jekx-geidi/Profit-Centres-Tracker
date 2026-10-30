# Profit Centres: database foundation

**Status:** 2026-10-30. Migrations 0001–0012, an opt-in loader (§9), a read-only database review (§10), a security audit with fixes (§11) and function search-path hardening (§12), tested on local, disposable PostgreSQL 15, 16 and 17 (CI runs all three). A Supabase **development** project exists (`geidi-profit-centres-dev`, PostgreSQL 17.11) with **0001–0011 applied** (§7). Migration 0012 (identity links for the API and MCP, [AUTH.md](AUTH.md)) is local only, pending approval; it has a tested rollback (`db/rollback/0012_identity_links.sql`) and a prepared, not yet run, DEV runbook ([AUTH_DEV_RUNBOOK.md](AUTH_DEV_RUNBOOK.md)). No data is loaded, no application is connected, and no other Geidi database was touched. The role model is **proposed** until Finance confirms who may do what.

The offline CSV pipeline (`run`, `review`) does not use the database and is unchanged. `load-db` is the one explicit command that writes to it (§9).

## 1. Where it should live (undecided)

The reference pack's architecture ([ARCHITECTURE_PROPOSAL.md §2, §3.3](Profit_Centres_AI_Reference_Pack/ARCHITECTURE_PROPOSAL.md)) says Profit Centres tables should go "in a `profit_centres` schema in the [GEIDIMCP-103] replica Postgres. No separate database is created." The Phase 1.5A brief targets Supabase.

The migrations are plain PostgreSQL 15+ in one schema, `profit_centres`, so they can go either way. Supabase-specific grants are applied only if Supabase's roles exist. **Paul or Nicko should decide which**, and **it must not be Fiscus's Supabase project**: Profit Centres does not share Fiscus's database or duplicate its tables.

## 2. Entity relationships

```mermaid
erDiagram
  legal_entities ||--o{ cost_centres : "owns (null = shared)"
  legal_entities ||--o{ source_account_entities : "owns account"
  legal_entities ||--o{ ownership_assignments : "scopes (null = all)"
  legal_entities ||--o{ cost_approval_rules : "scopes (null = all)"
  legal_entities ||--o{ expense_lines : "confirmed entity"
  cost_centres ||--o{ business_unit_mappings : "maps to"
  cost_centres ||--o{ ownership_assignments : "default centre"
  cost_centres ||--o{ allocation_lines : "receives share"
  processing_runs ||--o{ run_inputs : "read files (sha256)"
  processing_runs ||--o{ expense_lines : "loaded"
  processing_runs ||--o{ evidence_references : "first saw"
  processing_runs ||--o{ cost_allocations : "computed"
  processing_runs ||--o{ financial_exceptions : "raised"
  expense_lines ||--o{ cost_approval_decisions : "decided on"
  expense_lines ||--o{ cost_allocations : "split"
  expense_lines ||--o{ settlement_links : "paid by"
  expense_lines ||--o{ revenue_evidence_links : "resold as"
  expense_lines ||--o{ financial_exceptions : "about"
  evidence_references ||--o{ settlement_links : "pays"
  evidence_references ||--o{ financial_exceptions : "about"
  cost_approval_rules ||--o{ cost_approval_decisions : "cited by"
  cost_allocations ||--|{ allocation_lines : "sum = line amount"
```

`payment_approval_decisions`, `user_roles`, `audit_events` and `schema_migrations` stand alone. Payment decisions reference a payment by text (`payment_ref`) and are deliberately **not** linked to cost decisions.

| Table | Holds | Python / register equivalent | Change rules |
|---|---|---|---|
| `legal_entities` | Entities, proposed or confirmed | entity names in the ledger | Finance; status only |
| `cost_centres` | **Pointers** to centres in Omega or Xero tracking (GEIDIMCP-48) | `centre_ref` | Finance; every row names its authority |
| `business_unit_mappings` | Source Business Unit → centre | `registers/business_unit_mappings.csv` | Finance; "Unknown" never mapped; no overlaps |
| `source_account_entities` | Source account (e.g. Wise balance) → entity | `registers/fiscus_balance_entities.csv` | Finance; no overlaps |
| `ownership_assignments` | Accountable owner per supplier | `registers/owners.csv` | Finance; close by `effective_to`; no overlaps |
| `cost_approval_rules` | Standing rules | `registers/approval_rules.csv` | Owner (own) or Finance; terms fixed; revoked once |
| `cost_approval_decisions` | Cost-owner decisions | `registers/approvals/<YYYY-MM>.csv` | Append-only, hash-chained |
| `payment_approval_decisions` | Payment decisions (proposed) | none | Payment approver only; append-only |
| `expense_lines` | Accounting expense lines | `ExpenseLine` / `expense_ledger.csv` | Pipeline; immutable |
| `evidence_references` | References to bank/card lines held elsewhere | `ReconciledTransaction`, `FiscusTransaction` keys | Pipeline; immutable; **no amounts** |
| `settlement_links` | Evidence pays an accounting line | stated matches (`classify.py`) | Proposed, then decided by a **different** person |
| `revenue_evidence_links` | Cost → revenue | `registers/revenue_links.csv` | Same; only `direct_id`/`procurement_link` can be verified |
| `cost_allocations`, `allocation_lines` | Shared-cost splits | `allocations.split` | Append-only; lines sum exactly to the line amount |
| `financial_exceptions` | The exception queue | `exception_queue.csv` | Raised by pipeline/Finance; resolved once by Finance |
| `processing_runs`, `run_inputs` | Runs and input file hashes | `run_manifest.json` | Frozen once finished |
| `audit_events` | Every register change, before and after | git history today | Append-only; written by trigger |

## 3. Financial integrity, built into the schema

- **Money:** `numeric(18,2)` with an explicit `currency char(3)`. No floating-point types (tested against the catalog).
- **No double counting:** only `expense_lines` (accounting documents) carry amounts. Bank and card lines are `evidence_references` with a fingerprint and **no amount, payee or cardholder**, so they can't be summed or allocated as expense. Allocations and cost decisions reference `expense_lines` only. A verified settlement link says which document a payment pays; it doesn't add money.
- **No WTW/Fiscus duplication:** no transaction table for Wise, Fiscus or banks. Fiscus keeps its data; Profit Centres keeps a reference.
- **Idempotent imports:** `load_expense_line` and `record_evidence` return `inserted`, `unchanged` or `conflict`. A changed source row is never overwritten: the expense line keeps its first version, a second evidence copy is kept beside the first, and a `conflicting_records` exception is raised.
- **No automatic approval of unresolved records:** an `auto-approved-by-rule` decision is refused if the cited rule doesn't cover the line (same logic as `approvals.evaluate`, parity-tested) or if the line has an open exception. Nothing in the database creates decisions; that row type is recorded by a person.
- **Owners only:** a cost decision is refused unless the recorder is the line's accountable owner on its date. The period must match the line's.
- **Append-only history:** cost and payment decisions, audit events, run inputs, expense lines, evidence and allocations refuse UPDATE, DELETE and TRUNCATE by trigger. That includes the database owner unless they disable the trigger, which the chain then exposes.
- **Tamper evidence:** each cost decision stores `row_hash` = SHA-256 of its content and the previous row's hash. The chain position is assigned under a lock. `verify_cost_decision_chain()` lists any row that no longer matches.
- **Who and when:** `recorded_by`, `decided_by`, `resolved_by` and the like are set by the database from the session, never taken from the client.
- **Reproducibility:** every run records its tool version, parameters and input SHA-256s. A finished run cannot change.
- **Effective dates:** ownership, mappings, account→entity and centres have validity ranges, with overlap checks under an advisory lock (no extension needed).

## 4. Local development and tests

Database tests run only when `PROFIT_CENTRES_TEST_DATABASE_URL` points at a **disposable** PostgreSQL where the user can create databases and roles. Each test clones a fresh database from a migrated, seeded template, then drops it. Without the variable they are skipped and say so.

```sh
.venv/Scripts/python -m pip install -e ".[dev,db]"

# Option A: Docker
docker run --rm -d --name pc-pg -p 54329:5432 -e POSTGRES_HOST_AUTH_METHOD=trust postgres:15

# Option B (Windows, no Docker): the PostgreSQL bundled in the `pgserver` package. If your
# user folder has a non-ASCII character (e.g. "ñ"), PostgreSQL fails during initdb, so copy
# the binaries to an ASCII path first:
#   pip install pgserver
#   copy .venv/Lib/site-packages/pgserver/pginstall to C:\Users\Public\pc-pgtest\pg
#   C:\Users\Public\pc-pgtest\pg\bin\initdb -D C:\Users\Public\pc-pgtest\data -U postgres --auth=trust --encoding=UTF8 --locale=C
#   C:\Users\Public\pc-pgtest\pg\bin\pg_ctl -D C:\Users\Public\pc-pgtest\data -o "-p 54329 -c listen_addresses=localhost" -l C:\Users\Public\pc-pgtest\server.log start

PROFIT_CENTRES_TEST_DATABASE_URL=postgresql://postgres@localhost:54329/postgres .venv/Scripts/python -m pytest
```

CI runs the same tests in a separate `db-migrations` job against a `postgres:15` service container.

What the tests cover (`tests/test_db_migrations.py`, `tests/test_db_static.py`):
- clean migration;
- refusing to re-apply a migration;
- full rollback of a failing migration;
- seed refused without the flag;
- column types and grants checked against the catalog;
- constraints;
- immutability of approvals, payments and audit;
- tamper detection in the chain;
- recorder spoofing ignored;
- every role boundary;
- no DELETE for the app;
- rules fixed once made, and revoked once;
- referential integrity;
- allocation totals checked at commit, with nothing kept on failure;
- approved-centre-only allocation;
- frozen runs;
- idempotent and conflict-safe imports;
- SQL `rule_covers` matching Python `approvals.evaluate` on the fixtures;
- auto-approval blocked by an open exception;
- exceptions resolved once;
- four-eyes links and hard-method-only revenue links;
- audit rows.

## 5. Roles and row-level security (proposed)

Application roles live in `profit_centres.user_roles`, as Fiscus does: sign-in proves who you are, and the app's own table says what you can do. Every table has RLS. The app connects through one group role, `profit_centres_app`, which has column-level UPDATE where updates are allowed and **no DELETE or TRUNCATE anywhere**.

| Capability | reviewer | cost_owner | finance | payment_approver | admin | pipeline |
|---|---|---|---|---|---|---|
| Read registers, expense lines, allocations, exceptions, runs | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Read cost decisions | all | **own only** | all | — | all | — |
| Record a cost decision | — | **own lines only** | — | — | — | — |
| Create / revoke standing rules | — | own | any | — | — | — |
| Read or record payment decisions | — | — | read | **read, record** | read | — |
| Keep entities, centres, mappings, ownership | — | — | ✓ | — | — | — |
| Read evidence references and account→entity (source identifiers) | — | — | ✓ | — | — | ✓ |
| Read revenue links (margin) | — | — | ✓ | — | ✓ | — |
| Propose links / decide links | — | — | ✓ / ✓ (not own) | — | — | propose |
| Raise / resolve exceptions | — | — | ✓ / ✓ | — | — | raise |
| Load runs, expense lines, evidence | — | — | — | — | — | ✓ |
| Grant roles | — | — | — | — | **reviewer and cost_owner, to others only** (0010) | — |
| Revoke roles (once, never revived) | — | — | — | — | others only | — |
| Read audit events | — | — | ✓ | — | ✓ except evidence and account→entity rows (0010) | — |

Finance, payment_approver, admin and pipeline are granted only by the database owner (0010). The full tested matrix, including the reporting login, is in §11.

Someone with no role sees nothing. Anonymous (`anon`) has no privilege at all on the schema.

## 6. Security limitations

- **Trusted owner.** The migration owner (Supabase `postgres`, or the replica's owner) is not subject to RLS and can disable triggers. The hash chain makes edits to cost decisions **detectable**, not impossible. Owner credentials must be held by very few people and never reach an application or browser.
- **Service role.** Supabase's `service_role` key bypasses RLS. It must stay server-side (a pipeline job), never in a browser, a repo or `.env.example`.
- **Identity.** `current_actor()` uses the JWT `email` claim **only** when the session's login is listed in `trusted_claim_logins` (by default `authenticator`, Supabase's gateway login, which verifies the JWT). Every other session is its own login name (0010; before it, any direct login could claim any identity). With Supabase Auth over Entra, confirm that the email claim equals the UPN used in the registers, or map it explicitly. The gateway's password is as powerful as every user's identity combined, so it must stay with Supabase.
- **Data API exposure.** These migrations do **not** add `profit_centres` to Supabase's exposed schemas. Exposing it is a separate, reviewed decision.
- **Source identifiers.** `account_ref` can name a person (a personal-profile Wise balance). It is visible only to Finance and the pipeline. Cardholder names are never stored.
- **Payment approvals** are a placeholder table so the two kinds of approval cannot be mixed. Their real shape and authority belong to Finance.
- **Not yet:** encryption beyond what the host provides; per-entity row restrictions (everyone with a role sees every entity); retention rules; rate limits. All need Finance and Wayne's input.
- **Overlap checks** use triggers with advisory locks, which are correct for this workload but not a database constraint. A bulk load that bypasses triggers (as owner) could create overlaps.

## 7. Applying to an approved Supabase development project

**State of `geidi-profit-centres-dev` (2026-10-30):** 0001–0011 applied. 0001–0009 went through Supabase's migration tool (listed in its migration history); 0010 and 0011 were run in the SQL editor, so only `profit_centres.schema_migrations` lists them. That table is the authority. Checked read-only after 0011: F1–F5 fixed (§11), all 29 functions pin their search path (§12), no function executable by PUBLIC, every table under RLS, decision chain intact. Security Advisor: one INFO, `trusted_claim_logins` has RLS and no policy, which is intended (owner-only). No data is loaded, no application is connected, and no role has been granted. Whether the schema is exposed to the Data API must be confirmed in the dashboard (Settings → API).

Only after Paul or Nicko approve the location (§1) and Wayne reviews this design. Never against production, and never against Fiscus's project.

1. **Get a development project.** Create it, or have it created, in the agreed organisation and region. Record its project ref in the Plane ticket, never in this repo.
2. **Connect as the owner from a trusted machine.** Use the direct connection string from the dashboard (Settings → Database), held in your own environment, never committed:
   ```sh
   export PC_DEV_DATABASE_URL='postgresql://postgres:<password>@db.<ref>.supabase.co:5432/postgres'   # your shell only
   ```
3. **Apply the migrations in order.** Each is one transaction and refuses to run twice:
   ```sh
   for f in db/migrations/0*.sql; do psql "$PC_DEV_DATABASE_URL" -v ON_ERROR_STOP=1 -f "$f" || break; done
   ```
   Or paste each file, in order, into the SQL editor. To use the Supabase CLI (`supabase db push`), copy the files into `supabase/migrations/` with timestamp prefixes, keeping the same order.
4. **Check the result:**
   ```sql
   select * from profit_centres.schema_migrations order by version;           -- 0001 … 0011
   select relname from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = 'profit_centres' and c.relkind = 'r' and not c.relrowsecurity;  -- no rows
   select * from information_schema.role_table_grants
    where table_schema = 'profit_centres' and grantee in ('anon', 'PUBLIC');  -- no rows
   ```
5. **Optional synthetic data, development only:**
   ```sh
   psql "$PC_DEV_DATABASE_URL" -v ON_ERROR_STOP=1 -c "set profit_centres.allow_synthetic_seed = 'on'" -f db/seed/synthetic_seed.sql
   ```
   This needs one session, so the `set` and the file must run together, as above.
6. **Leave the schema unexposed** (Settings → API → Exposed schemas) until access is reviewed.
7. **Roles for real people** are added only with Finance's approval, by an admin, through `user_roles`.
8. **Run the test suite against a disposable copy, not the project**: the tests create and drop databases.

## 8. Pending decisions

| Decision | Who |
|---|---|
| Location: Supabase development project or the GEIDIMCP-103 replica | Paul, Nicko |
| The role boundaries in §5, especially who reads decisions and margin | Finance (Suzyn), Paul |
| Payment approval: whether it belongs here at all, and its shape | Finance |
| Retention of decisions, audit and exceptions | Finance |
| How sign-in identity maps to register UPNs (Entra, Supabase Auth) | Wayne, Sir Jun |
| Real centres (GEIDIMCP-48), entities, owners and mappings | Nicko, Finance |
| Security review of this schema before any shared deployment | Wayne |
| How Finance wants corrected source lines handled (the loader never replaces one) | Finance |

## 9. Loading a pipeline run (Phase 1.5B)

`python -m profit_centres load-db` is the **only** command that writes to a database, and only when asked. `run`, `review`, `validate` and `verify-reference-pack` never open a connection, even when the database variable is set (tested).

### What it writes, and what it never writes

```
CSV inputs ──► pipeline.build (the same validation as run/review) ──► persistence.build_payload ──► persistence.load
                                                                      (pure, deterministic)          (one transaction)
```

| Written | How |
|---|---|
| `processing_runs`, `run_inputs` | One run per import, with each input's SHA-256 (the run manifest) |
| `expense_lines` | `load_expense_line`, with original coding (`tracking`, `recurring_class`, `internal_or_passthrough`, migration 0008) and a fingerprint of every field. A confirmed legal entity is linked only by an exact name match; proposed ones are not used |
| `evidence_references` | `record_evidence`: every bank-import version and every Fiscus row, as **key + fingerprint only**. The Fiscus fingerprint deliberately leaves out the cardholder |
| `financial_exceptions` | `raise_exception_once` (0008): an identical open exception is not raised again. Account labels are replaced by `account:<hash>` / `evidence:<hash>`, because every role can read exceptions; Finance follows `evidence_reference_id` to the row only it can read. Evidence conflicts are raised by the database itself, so the pipeline's copy of those is not sent twice |

**Never written:** ownership, mappings, entities, centres or rules (Finance's, under RLS), cost decisions (owners'), payment decisions, allocations or links. Nothing is inferred to fill them.

**Results per row:** `inserted`, `unchanged` (an identical re-import) or `conflict` (the source changed). On a conflict the stored version is kept, a `conflicting_records` exception is raised, and nothing is overwritten.

### Set-up (a database administrator, once per database)

```sql
-- A login with no special attributes: not superuser, not BYPASSRLS, not the schema owner.
create role pc_pipeline login password '<from your secret store>';
grant profit_centres_app to pc_pipeline;
-- The database owner records its application role (since 0010, admins cannot grant 'pipeline'):
insert into profit_centres.user_roles (actor, role) values ('pc_pipeline', 'pipeline');
```

The loader's identity is its **login name** (`session_user`). It refuses to run if it is:
- a superuser or a BYPASSRLS role;
- the schema owner;
- carrying a client-set `request.jwt.claims`;
- without an active `pipeline` role;
- connected to a database whose applied migrations differ from `db/migrations`.

It never switches to a stronger role to get past a refusal.

### Running an import

```sh
pip install -e ".[db]"
# Validate and count first. Nothing is contacted:
python -m profit_centres load-db --v0 cost-review-v0.csv --period 2026-10 --fiscus fiscus-2026-10.csv --dry-run
# Then, with the connection string only in your own shell (never a flag, never a file in the repo):
export PROFIT_CENTRES_DATABASE_URL='postgresql://pc_pipeline:<password>@<host>:5432/<db>'
python -m profit_centres load-db --v0 cost-review-v0.csv --period 2026-10 --fiscus fiscus-2026-10.csv
```

Output is counts per table and status. The connection string, file paths outside the file name, account labels and row values are never printed. Database errors are reported by SQLSTATE and primary message only, never by `DETAIL`, which can quote row values.

### When something fails

- **Invalid input:** stops before any connection, exactly as `run` would.
- **Refused connection** (role, version, identity): exit 1, nothing written.
- **Database rejects a row** (a constraint, a type): the whole import rolls back. A bare `failed` run with only the SQLSTATE is recorded, so the attempt is visible. Fix the input or the register and run the import again; re-running is safe.
- **Connection fails:** exit 2, "details withheld".
- Two imports at once are serialised by an advisory lock.

### Limits

- Exceptions from earlier imports are not closed when a later import no longer raises them; Finance resolves them.
- A changed expense line is never replaced; correcting a source line needs a new source line, or a decision on how Finance wants corrections handled.
- Superseded bank versions are stored as separate evidence references. There is no "current version" flag in the database yet.
- The Fiscus fingerprint covers payee and description text, so re-categorising in Fiscus between two exports shows as a conflict (as in the CSV pipeline). An `updated_at` from Fiscus would fix this (WTW_FISCUS_INTEGRATION N4).
- Only the CLI is supported; there is no service or schedule.

### Migration compatibility

- The loader requires the database's applied migrations to equal `db/migrations` exactly, and refuses otherwise.
- Migration **0008** adds the three coding columns (default `''`, so it applies to an existing 0007 database) and replaces `load_expense_line` and `record_evidence`. Their signatures are unchanged.
- **0008 also fixes a 0007 permission bug.** Finance could not insert ownership, mappings or account→entity rows, because the overlap triggers called a function the app may not execute. The trigger functions now run with owner rights. The helper stays owner-only, since it builds SQL from its arguments.

## 10. Read-only database review (Phase 1.5C)

`python -m profit_centres review-db --month YYYY-MM` writes `outputs/db-reviews/<month>/index.html` and a `report_manifest.json` from what is stored. It uses the CSV review page's design.

The CSV `review` is unchanged and remains the only way to see card spend amounts and Business Units, which the database deliberately does not store.

### How it reads

- **One transaction:** read-only, at REPEATABLE READ, so the whole page comes from one snapshot. It always ends in a rollback.
- **No writes at all:** no inserts, no migrations, no imports.
- **A separate variable:** the connection string comes only from `PROFIT_CENTRES_REPORTING_DATABASE_URL`, which is distinct from the loader's variable, so the loader's write-capable login is never reused. It is never printed or written to the manifest.
- **Preflight refuses:**
  - a superuser or a BYPASSRLS role;
  - the schema owner;
  - a client-set `request.jwt.claims`;
  - a login with no role in `user_roles`;
  - a migration mismatch;
  - **any login that can write to `profit_centres`**.

### Reporting logins (set-up)

Migration **0009** adds `profit_centres_reader`: USAGE, SELECT on every table, and EXECUTE on the read-only functions. Nothing else. A reporting login belongs to that role only, and is named by the person's UPN, so `current_actor()` (the login name) matches `user_roles`:

```sql
create role "finance.person@geidi.example" login password '<from your secret store>';
grant profit_centres_reader to "finance.person@geidi.example";
-- the database owner records what the person may see (Finance's decision; an admin may grant only reviewer or cost_owner):
insert into profit_centres.user_roles (actor, role) values ('finance.person@geidi.example', 'finance');
```

```sh
export PROFIT_CENTRES_REPORTING_DATABASE_URL='postgresql://finance.person%40geidi.example:<password>@<host>:5432/<db>'
python -m profit_centres review-db --month 2026-10
```

### What each role sees (RLS, unchanged)

| | finance | reviewer | cost_owner | no role |
|---|---|---|---|---|
| Expense lines, ownership, centres, mappings, exceptions, runs | ✓ | ✓ | ✓ | refused |
| Cost decisions | all | all | **own only**; others' lines show "Not visible to your role" | refused |
| Decision-history integrity check | ✓ | ✓ | not available (it needs every decision) | refused |
| Evidence-reference counts | ✓ | not available | not available | refused |

### What the page shows, and what it cannot

| Metric | Source | Notes |
|---|---|---|
| Expense totals per currency | `expense_lines` for the month | Each line once, however often imported. Currencies never added together |
| Ownership coverage | `ownership_assignments`, same matching as `accountable_owner()` | An entity-specific assignment matches only lines whose entity Finance has confirmed |
| Centre coverage | the owner's approved default centre, or the latest allocation | Otherwise "Unallocated" |
| Approval status | latest decision per line; otherwise a covering rule (`rule_covers`); otherwise "Awaiting decision" | Rule notes such as "revoked" are not reproduced |
| Business Unit mapping | the mapping register in force that month | **Card spend by Business Unit: not available.** Evidence keeps no Business Unit (Fiscus is its source) |
| Bank and card evidence | `evidence_references` (Finance only) | **Counts only.** No amounts are stored, so card or bank spend totals are not available and are never expense |
| Open and resolved exceptions | `financial_exceptions` | Account identifiers appear only as pseudonyms |
| Run provenance | `processing_runs`, `run_inputs` | Every run that touched the month, failed ones included, with input SHA-256s |
| Data completeness | derived | No run, only failed runs, several runs, unconfirmed entities, hidden decisions, no approved mapping |

Timestamps are shown in UTC whatever the server's time zone. The same database state and role give the same bytes.

### Security findings fixed in 0009

- **`effective_cost_decisions` bypassed RLS.** A view runs with its owner's rights by default, so any user, even one with no role, could read every cost decision through it. It is now `security_invoker`. A regression test covers it, and a static check requires `security_invoker` on every view in the migrations.

### Limits

- The page does not reproduce the CSV page's "covered by rule" notes for revoked or expired rules; it shows the decision, the covering rule, or "Awaiting decision".
- The integrity check is an invoker function. A cost owner would see only their own rows and get false results, so it runs only for roles that see every decision.
- No per-entity restriction yet: every role with access sees every entity's lines (§6).
- Owners' default centres are used for centre coverage; there is no centre per expense line otherwise.

### Next

Merge the CSV and database review pages into one view where the stored data allows, once Finance has used both. Add a centre-per-line decision (allocation or owner default) once GEIDIMCP-48 sets the centres.

## 11. Security audit (Phase 1.5D)

An audit of migrations 0001–0009, with every finding reproduced against a local database before it was fixed. Fixes are in migration **0010**; regression tests are in `tests/test_db_security.py` (44 tests) and `tests/test_db_static.py`.

**Tested** means a test in this repo asserts it against PostgreSQL 16. **Proposed** means it is a design choice Finance has not confirmed.

### Security architecture

| Layer | Control |
|---|---|
| Identity | `current_actor()`: the verified JWT email, only through a trusted gateway login (`authenticator`); otherwise the database login. Application roles live in `user_roles` |
| Database roles | `profit_centres_app` (signed-in users and the pipeline): column-level writes, no DELETE or TRUNCATE. `profit_centres_reader` (reporting): SELECT and read-only functions only. The owner runs migrations only |
| Rows | RLS on every table, with one policy per capability (§5) |
| History | Triggers refuse UPDATE, DELETE and TRUNCATE on decisions, audit, inputs, lines, evidence and allocations. Cost decisions are hash-chained |
| Provenance | Who-columns and recorders are stamped by the database (0010), never taken from the client |
| Functions | `SECURITY DEFINER` only where needed, each with a pinned `search_path`. No EXECUTE for PUBLIC. The owner-rights helper that builds SQL is callable only by the owner |
| Views | `security_invoker` on every view (0009) |
| Application | `load-db` and `review-db` refuse superusers, BYPASSRLS roles, the schema owner, client-set claims and migration mismatches. `review-db` also refuses any login that can write |

### Threat model

| Threat | Mitigation | Status |
|---|---|---|
| A signed-in user acts as someone else | Claims trusted only from the gateway (0010) | Tested |
| A user reads data outside their role | RLS; `security_invoker` views; audit rows for source identifiers Finance-only | Tested |
| A user approves, edits or deletes history | Append-only triggers, no DELETE grants, only owners decide their own lines | Tested |
| An insider defeats four-eyes or forges provenance | Proposer and who-columns stamped; the decider must differ from the proposer | Tested |
| An admin escalates through role grants | Admins grant reviewer and cost_owner only, never to themselves; roles are revoked once, never revived | Tested |
| SQL injection | Parameters everywhere in Python; the only dynamic SQL is the owner-only overlap helper | Tested with hostile text |
| A reporting login writes | No write privilege at all, a read-only transaction, and preflight refuses writable logins | Tested |
| The owner or service role tampers | Not prevented (owner bypasses RLS and can disable triggers). Decision tampering and deletion are **detected** by the chain | Tested detection; residual risk |
| Stolen gateway, pipeline or reader credentials | Out of scope for the schema: secrets management, network restriction, rotation | Residual risk |

### Findings

| ID | Severity | Finding | Reproduced | Fix |
|---|---|---|---|---|
| F1 | **High** | **Identity spoofing.** `current_actor()` trusted `request.jwt.claims` from any session, so any direct login (a reviewer, the pipeline) could set the claim and act as anyone | A reviewer's login read Finance-only evidence; the pipeline login recorded a cost decision as cost owner alex | 0010: claims are trusted only from `trusted_claim_logins` (default `authenticator`; owner-only table) |
| F2 | **High** | **Four-eyes bypass and provenance forgery.** `proposed_by`, `assigned_by`, `created_by`, `operator`, `raised_by` and `granted_by` accepted client values | Finance proposed a link "as" a colleague, then verified it; ownership was written with a forged `assigned_by` | 0010: stamped by trigger on insert |
| F3 | Medium | **Admin escalation.** (a) An admin could grant finance, payment_approver, admin or pipeline to any other account, including a puppet. (b) An admin could clear `revoked_at` and revive a revoked role | Both succeeded | 0010: admins grant only reviewer and cost_owner; revocation only, once, stamped |
| F4 | Medium | **Source identifiers leaked through audit.** Admins cannot read evidence or account→entity rows, but their audit rows held the account labels | An admin read `account_ref` from `audit_events` | 0010: those audit rows are Finance-only |
| F5 | Low | **PUBLIC could execute 20 functions** created after 0001 (PostgreSQL's default). Not exploitable: there is no schema USAGE for PUBLIC, and trigger functions cannot be called directly | Catalog query | 0010 revokes. The default cannot be removed per schema (a first attempt with `ALTER DEFAULT PRIVILEGES IN SCHEMA` was a no-op, caught by a test), so every future migration that creates functions must revoke too; a static test enforces it |
| P1 | High, fixed in 0009 | `effective_cost_decisions` ran with its owner's rights: anyone, even with no role, read every decision | — | `security_invoker`; a static test requires it on every view |
| P2 | Medium, fixed in 0008 | The overlap triggers called an owner-only helper, so Finance could not write ownership or mappings. Granting EXECUTE would have let anyone run SQL as the owner | — | The trigger functions run with owner rights; the helper stays owner-only (a regression test calls it and is refused) |

Checked and found sound:
- every `SECURITY DEFINER` function pins `search_path = profit_centres, pg_temp`;
- no role but the owner can CREATE in the schema, alter tables, drop policies or disable triggers;
- no login can `SET ROLE` to a stronger role;
- GRANTs by non-owners take no effect;
- trigger privileges are not needed by callers;
- table access is column-limited for every UPDATE.

### Role-permission matrix (tested)

`test_role_permission_matrix` runs every action below as each identity, inside a rolled-back transaction, and requires exactly this result. Signed-in users go through the gateway; the pipeline and the reporting login connect directly.

| Identity | Read evidence | Read audit | Read every cost decision | Read payments | Read revenue links | Add entity | Add ownership | Add own rule | Cost decision as self | Payment decision | Start a run | Grant reviewer | Edit a decision | Delete lines |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| No role | — | — | — | — | — | — | — | — | — | — | — | — | — | — |
| Reviewer | — | — | ✓ | — | — | — | — | — | — | — | — | — | — | — |
| Cost owner | — | — | own only | — | — | — | — | ✓ | ✓ | — | — | — | — | — |
| Finance | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | — | — | — | — | — | — |
| Payment approver | — | — | — | ✓ | — | — | — | — | — | ✓ | — | — | — | — |
| Admin | — | ✓ (not evidence rows) | ✓ | ✓ | ✓ | — | — | — | — | — | — | ✓ | — | — |
| Pipeline (login) | ✓ | — | — | — | — | — | — | — | — | — | ✓ | — | — | — |
| Reporting login (finance) | ✓ | ✓ | ✓ | ✓ | ✓ | — | — | — | — | — | — | — | — | — |

This is **tested behaviour of a proposed policy**: Finance has not confirmed these boundaries.

### PostgreSQL compatibility

| Version | Status |
|---|---|
| 17.11 | **Tested locally** (Docker `postgres:17`, the same minor version as the Supabase development project): every migration, the loader, reporting and the security suite, 156 tests |
| 16.2 | **Tested locally**: every migration, the loader, reporting and the security suite, 156 tests |
| 15 | **Untested locally.** The download of PostgreSQL 15 binaries was not permitted on the workstation. The SQL uses nothing newer than 15 (`security_invoker` needs 15+, and a test requires at least 15). The CI job runs everything on 15 and 16, but has not run yet |

### CI requirements

The `db-migrations` job runs:
- the static, migration, loader, reporting and security tests;
- on `postgres:15`, `postgres:16` and `postgres:17` service containers;
- with trust authentication, inside the job only.

The tests create the logins they need: `authenticator`, `pc_pipeline` and the reader logins. No credentials are stored in the repo. The job fails if the database tests are skipped instead of run. **It has not run on Foundry**: that needs a push, and a runner that supports services.

### Deployment prerequisites

1. Paul or Nicko decide where the schema lives (§1). Wayne reviews this section and §6.
2. On Supabase: `authenticator` stays the only entry in `trusted_claim_logins`. On a plain PostgreSQL with no gateway, delete that row, so no session can assert an identity.
3. The owner creates the pipeline login and the reader logins (§9, §10) and grants finance, payment_approver, admin and pipeline. Admins grant only reviewer and cost_owner.
4. Secrets for the owner, `authenticator`, the pipeline and the readers live in the approved vault, and are rotated.
5. The schema stays unexposed to the Data API until reviewed.
6. CI passes on every PostgreSQL version in the matrix.

### Remaining risks

- The owner and the service role bypass RLS. Tampering is detected (decisions) or logged (audit), not prevented.
- Whoever holds the gateway login can act as any user.
- Cost owners set their own standing rules, with no Finance cap.
- `decided_at` can be backdated or set in the future.
- There is no per-entity restriction.
- The overlap checks are triggers, not constraints.
- The payment-approval table is a placeholder.
- The `SECURITY DEFINER` review was done by hand. Search paths are now checked automatically: a static test and a catalog test require every function to pin `search_path = profit_centres, pg_temp` (§12).

## 12. Function search paths (0011)

Supabase's Security Advisor flagged 19 functions (lint 0011, `function_search_path_mutable`); after 0010 it would be 20. These are the functions that run with the caller's rights and resolved names through the **caller's** `search_path`. The `SECURITY DEFINER` functions already pinned theirs.

### Finding F6 (medium, fixed in 0011)

`is_actor()` runs inside the row-level security policies. It called `lower()` unqualified. A caller who could create a function and set `search_path = <own schema>, pg_catalog` could replace `lower()` and make `is_actor()` true for every row.

Reproduced on 0001–0010 (local PostgreSQL 16): cost owner sam saw **2** cost decisions (alex's too) instead of 1. After 0011: 1. On Supabase this needs a login that can create functions; the Data API cannot run DDL, so it was not exploitable through the app.

### What 0011 does

- Pins `search_path = profit_centres, pg_temp` on all 20 functions, by name, for review.
- Ends with a check that aborts the migration if any function in the schema is still unpinned.
- Re-runs the PUBLIC execute revoke (`ALTER FUNCTION` does not change privileges).

Each function was checked before pinning:
- every table, type and Profit Centres function it uses is written `profit_centres.<name>`;
- every unqualified name is a `pg_catalog` built-in (`lower`, `now`, `to_jsonb`, `jsonb_*`, `sha256`, `encode`, `convert_to`, `to_char`, `hashtext`, `pg_advisory_xact_lock`, `sum`, `max`, `lag`, `left`);
- `pg_catalog` is always searched first, so no resolution changes;
- `pg_temp` is last, so temporary objects never shadow real ones.

`cost_decision_hash` produces the same hash before and after; a test records decisions on 0001–0010, applies 0011 and verifies the chain.

### Cost

A function with `SET` cannot be inlined, and the setting is applied on every call. `is_actor` and `rule_covers` run once per row inside policies. That is acceptable at Profit Centres' volumes. If it ever matters, the alternative is to qualify every built-in as `pg_catalog.<name>` and pin `search_path = ''`.

### Tests

- `test_db_static.py::test_every_function_pins_its_search_path_by_the_last_migration`. It fails on 0001–0010 with exactly the 20 functions the advisor lists.
- `test_db_security.py::test_every_function_pins_its_search_path` checks the live catalog.
- `test_db_security.py::test_a_callers_search_path_cannot_hijack_a_policy_helper` is F6.
- `test_db_security.py::test_decisions_recorded_before_0011_still_verify_after_it` checks the hash chain.

### Not changed

16 foreign keys have no covering index (performance advisor, informational). They are left until there is real load.
