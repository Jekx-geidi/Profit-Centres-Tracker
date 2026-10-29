# Profit Centres: database foundation

**Status:** 2026-10-29. Migrations written and tested on a local, disposable PostgreSQL 16 only. **Not deployed anywhere.** No Supabase project was created and no Geidi database was touched. The role model is **proposed** until Finance confirms who may do what.

The offline CSV pipeline (`run`, `review`) does not use the database and is unchanged.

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
| Grant or revoke roles | — | — | — | — | **others only** | — |
| Read audit events | — | — | ✓ | — | ✓ | — |

Someone with no role sees nothing. Anonymous (`anon`) has no privilege at all on the schema.

## 6. Security limitations

- **Trusted owner.** The migration owner (Supabase `postgres`, or the replica's owner) is not subject to RLS and can disable triggers. The hash chain makes edits to cost decisions **detectable**, not impossible. Owner credentials must be held by very few people and never reach an application or browser.
- **Service role.** Supabase's `service_role` key bypasses RLS. It must stay server-side (a pipeline job), never in a browser, a repo or `.env.example`.
- **Identity.** `current_actor()` uses the JWT `email` claim when present, otherwise the database login. With Supabase Auth over Entra, confirm that the email claim equals the UPN used in the registers, or map it explicitly. If a client can choose its own claims (e.g. a direct connection that sets `request.jwt.claims`), RLS identity can be spoofed: the app must connect only through PostgREST or a server that sets the claims itself.
- **Data API exposure.** These migrations do **not** add `profit_centres` to Supabase's exposed schemas. Exposing it is a separate, reviewed decision.
- **Source identifiers.** `account_ref` can name a person (a personal-profile Wise balance). It is visible only to Finance and the pipeline. Cardholder names are never stored.
- **Payment approvals** are a placeholder table so the two kinds of approval cannot be mixed. Their real shape and authority belong to Finance.
- **Not yet:** encryption beyond what the host provides; per-entity row restrictions (everyone with a role sees every entity); retention rules; rate limits. All need Finance and Wayne's input.
- **Overlap checks** use triggers with advisory locks, which are correct for this workload but not a database constraint. A bulk load that bypasses triggers (as owner) could create overlaps.

## 7. Applying to an approved Supabase development project (not done)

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
   select * from profit_centres.schema_migrations order by version;           -- 0001 … 0007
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
