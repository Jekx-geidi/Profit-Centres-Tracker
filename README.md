# Profit Centres

A thin layer of registers, rules and joins over systems Geidi already runs. It owns four things nobody else does: the expense **owner register**, **approval rules and decisions**, **cost → revenue links**, and the **exception queue**. It owns nothing that already has an authority (Xero, Omega, ConnectWise, Entra, the MCP gateway).

Background, scope and open decisions: [docs/Profit_Centres_AI_Reference_Pack/](docs/Profit_Centres_AI_Reference_Pack/00_READ_FIRST.md) (kept unchanged). Field definitions: [docs/DATA_CONTRACT.md](docs/DATA_CONTRACT.md). WTW/Fiscus: [docs/WTW_FISCUS_INTEGRATION.md](docs/WTW_FISCUS_INTEGRATION.md). Bank-line imports and source boundaries: [docs/RECONCILIATION_INTEGRATION.md](docs/RECONCILIATION_INTEGRATION.md).

## Guardrails

- **Read-only.** Nothing here writes to Xero, ConnectWise, Entra, Omega or Plane. The run manifest records `live_system_calls: []`.
- **No re-scanning Xero history.** Input is the GEIDIMCP-46 v0 export. Full history waits on the GEIDIMCP-103 replica.
- **No owner is inferred.** Owners come only from `registers/owners.csv`, with evidence. Unowned spend goes to the exception queue.
- **No heuristic is a hard link.** Only `direct_id` / `procurement_link` with a source ID and evidence count.
- **No bank line is an expense.** Reconciliation imports are classified (payment, potential expense, transfer, credit, uncertain match, exception) and every row is kept in the audit file. Matching is the reconciliation source's job, never guessed here.
- **Decisions are append-only.** History is never edited; a changed mind is a new row.
- **Business Units belong to the source.** Fiscus keeps its list and its categorisation. `registers/business_unit_mappings.csv` only maps a source name to a centre, applies `approved` rows only, and never maps "Unknown". It stays header-only until Finance approves real mappings.
- **Card spend is not expense.** WTW/Fiscus is a transaction-data tool, not a reconciliation system. Its Wise card spend is shown on its own and never added to accounting expense, to bank lines, or across currencies. The cardholder name is never kept.
- **One currency at a time.** No total adds currencies together: no conversion basis is approved.
- **No staff pay, card detail or credentials** in the repo or outputs. `outputs/` is gitignored until Suzyn rules on data handling.

## Run

```sh
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"   # Windows; use .venv/bin/python elsewhere

# Check the registers (use as a PR check; --previous-registers also proves decisions were only appended,
# --source-categories checks mapped Business Unit names against a snapshot of the source's own list)
.venv/Scripts/python -m profit_centres validate --previous-registers path/to/registers-before

# Build outputs for one approval month (--reconciliation and --source-categories are optional)
.venv/Scripts/python -m profit_centres run --v0 path/to/cost-review-v0.csv --period 2026-10 --baseline-start 2025-10-01 \
    --reconciliation path/to/reconciliation-export.csv

# Add Wise card spend from a downloaded Fiscus (WTW) export to run or review (repeatable)
#   ... --fiscus path/to/fiscus-transactions-2026-10.csv

# Write the read-only review page for the month: outputs/reviews/2026-10/index.html (same options as run)
.venv/Scripts/python -m profit_centres review --v0 path/to/cost-review-v0.csv --period 2026-10 --baseline-start 2025-10-01

# Opt-in: load one validated run into PostgreSQL (docs/DATABASE.md section 9). --dry-run connects to nothing.
# The database is named only by $PROFIT_CENTRES_DATABASE_URL in your own shell; run and review never use it.
.venv/Scripts/python -m profit_centres load-db --v0 path/to/cost-review-v0.csv --period 2026-10 --dry-run

# Opt-in: read-only review page from the database (docs/DATABASE.md section 10) -> outputs/db-reviews/2026-10/index.html
# Needs a login in profit_centres_reader only, named by $PROFIT_CENTRES_REPORTING_DATABASE_URL in your own shell.
.venv/Scripts/python -m profit_centres review-db --month 2026-10

# Check the reference pack against its SHA-256 manifest
.venv/Scripts/python -m profit_centres verify-reference-pack

.venv/Scripts/python -m pytest
```

To try it on the synthetic fixtures, put `--registers tests/fixtures/registers` before the command and use `tests/fixtures/cost_review_v0_sample.csv`, `tests/fixtures/reconciliation_*.csv`, `tests/fixtures/fiscus_export_*.csv` and `tests/fixtures/source_categories.csv`.

`run` and `review` stop without writing anything if a register or input has errors (exit 1), or the period or an input file is invalid (exit 2). `run` writes to `outputs/`:

| File | Content |
|---|---|
| `expense_ledger.csv` | Canonical lines with stable `line_id`, original coding preserved |
| `supplier_accounts.csv` | One row per supplier per entity |
| `coverage.md` | Per-entity date range and totals, with gaps against `--baseline-start` |
| `exception_queue.csv` | Every exception, with a `category`: ownership, Business Unit mapping, bank matching, conflicting records, rules, evidence, decisions, revenue links, source data |
| `revenue_link_status.csv` | Each register link classed hard or candidate |
| `approval_pack_<YYYY-MM>.md` | One section per owner: to review (with the effective decision), covered by a standing rule, changes vs last month |
| `reconciliation_classification.csv` | With `--reconciliation`: every imported row and version, its class and reason, and its Business Unit mapping status and centre |
| `reconciliation_summary.md` | With `--reconciliation`: totals per class for current records; conflicts and superseded versions counted, never summed |
| `fiscus_card_spend.csv` | With `--fiscus`: every kept Fiscus row (current or conflict) with Sydney date, categorisation, mapping, entity and provenance. No cardholder name |
| `run_manifest.json` | Inputs and outputs with SHA-256, operator, parameters |

Re-running on the same inputs gives byte-identical files (except the manifest's `run_at`).

### Monthly review page

`review` writes `outputs/reviews/<YYYY-MM>/index.html` and a `review_manifest.json` with the input hashes. It is one static file with no scripts, no forms and nothing loaded from elsewhere, so it can be opened offline or attached for Finance and owners. It shows:

- an overview: entities, accounting expense per currency, bank lines (kept apart and never added to expense), ownership, approval status and coverage warnings;
- each owner's lines with centre, approval state, rule notes, source evidence and exceptions;
- recorded decisions with their history, and the standing rules that overlap the month;
- bank lines with their class and Business Unit mapping;
- every exception, grouped, with empty groups stated as such.

It is a report, not a tool: it has no buttons and records nothing. Missing data reads "Not available", never zero. It comes from the same in-memory run as `run`, so it never disagrees with the CSV outputs. Known limits: no currency conversion; Business Unit only for bank lines (the v0 export has none); centre for accounting lines only from the owner register.

### Finance application prototype (Phase 1.6A, demonstration only)

`prototype/` is a frontend-only demonstration of Finance and cost-owner workflows as they could look inside a unified WTW/Fiscus workspace. It runs on **synthetic data generated by this engine**, simulates every action in the browser tab, and connects to nothing.

```sh
python -m http.server 8765 --bind 127.0.0.1 --directory prototype   # then open http://127.0.0.1:8765/
cd prototype && node --test "tests/*.test.js"                        # 30 tests, no dependencies
python prototype/tools/build_data.py                                 # regenerate the synthetic data
```

Screens, workflows and limits: [docs/PHASE_1_6A.md](docs/PHASE_1_6A.md). Design and architecture: [docs/UNIFIED_FINANCE_UI.md](docs/UNIFIED_FINANCE_UI.md). What is and isn't settled with Fiscus: [docs/FISCUS_INTEGRATION_BOUNDARIES.md](docs/FISCUS_INTEGRATION_BOUNDARIES.md). The role switcher is not a sign-in and is not security.

### Database (proposed, not deployed)

`db/migrations/` holds versioned PostgreSQL migrations for a `profit_centres` schema: registers, append-only cost and payment approvals, links, allocations, exceptions, runs and audit, with row-level security on every table. Bank and card lines are stored only as references (no amounts), so they can never be counted as expense, and nothing from WTW/Fiscus is copied. `load-db` loads expense lines, evidence references (keys and fingerprints only), exceptions and the run manifest, as an unprivileged pipeline login under RLS, in one transaction; it never writes ownership, mappings, rules or decisions. Not applied to any shared database; where it should live (a Supabase development project or the GEIDIMCP-103 replica) is undecided. Design, local testing, security limits and the Supabase procedure: [docs/DATABASE.md](docs/DATABASE.md). The CSV pipeline does not need it.

### Checks (CI)

`.gitlab-ci.yml` runs on every branch and merge request: the full test suite, `verify-reference-pack` and `validate`, on Python 3.11; and a `db-migrations` job that runs the database tests against a throwaway `postgres:15` service. It has no deploy stage and needs no credentials; its only network use is installing packages. `tests/test_repo_structure.py` also checks that required files exist, register headers match the code, and no outputs, real decisions or `.env` files are tracked.

### Windows: long paths

The reference pack has long file names. Cloned into a deeply nested folder, a path can pass Windows' 260-character limit and Git fails with "Filename too long". Either clone to a short path (for example `C:\src\profit-centres`) or run `git config --global core.longpaths true` first.

### Reference pack integrity

`.gitattributes` makes Git check out the reference pack with the exact line endings its manifest hashed (CRLF for the brief, LF for the rest, as in the original pack) on Windows, macOS and Linux, whatever `core.autocrlf` is. Before it, a fresh Windows clone failed 6 of 7 checksums and a Linux clone failed 1. Nothing in the pack or its manifest was changed. `verify-reference-pack` and `tests/test_reference_pack.py` check it.

## Layout and readiness

| Module | Plan task | State |
|---|---|---|
| `model.py` | 1.2 | Done |
| `sources/cost_review_v0.py` | 1.3 | Done on synthetic data. Column mapping (`V0_COLUMNS`) is an assumption until the real export is in hand (0.4) |
| `ledger.py` | 1.4, 1.5 | Done |
| `owners.py` | 2.1, 2.2 | Done. Registers start empty: real owners need confirmation (2.3) |
| `approvals.py` | 4.1, 4.2 | Done. Approval channel (4.3) not decided |
| `decisions.py` | 4.4 (MVP form) | Done: `registers/approvals/<YYYY-MM>.csv`, append-only, rule citations checked. Real decision files are gitignored; production storage is a documented requirement, not built |
| `sources/reconciliation.py` | — | Interface and local CSV adapter done, synthetic data only. No real source connected |
| `classify.py` | — | Done: classification, safe repeated imports, version conflicts |
| `mappings.py` | — | Done: register, validation, resolution for bank lines. Production register header-only: real mappings wait on Finance and GEIDIMCP-48 |
| `pipeline.py` | — | Done: one in-memory run shared by `run` and `review` |
| `review.py` | 5.1 | Done: static monthly review page |
| `allocations.py` | brief §4 | Split engine done. No drivers chosen |
| `revenue.py` | 3.4 (register side) | Validation and hard/candidate classing done. Automatic matching blocked on ConnectWise access (3.2) and GEIDIMCP-94 |
| `audit.py` | 5.3 | Done: run manifest and reference-pack checksum verification |
| `sources/xero.py` | 1.6 / GEIDIMCP-103 | Blocked: raises `SourceBlocked` |
| `sources/cw_mirror.py` | 3.2 | Blocked: Octelium access |
| `sources/entra.py` | 2.4 | Blocked: GEIDIMCP-11 |
| `sources/fiscus.py` | — | `load_export` reads a downloaded export (synthetic data only so far). Live read blocked: path not agreed with Nicko (WTW_FISCUS_INTEGRATION §5) |
| `db.py`, `db/migrations/`, `db/seed/` | — | Done and tested on local PostgreSQL 16 (0001–0010; 0010 is the security hardening from the DATABASE.md §11 audit). PostgreSQL 15 untested locally; CI covers 15 and 16. Not deployed (DATABASE.md §1, §7) |
| `persistence.py` | — | Opt-in loader (`load-db`): payload, preflight, one-transaction import. Tested on local PostgreSQL (DATABASE.md §9) |
| `reporting.py` | 5.1 (database) | Opt-in read-only review (`review-db`) as a reader-only login under RLS. Tested on local PostgreSQL (DATABASE.md §10) |
| `card_spend.py` | — | Done: identity, duplicates, conflicts, fees, entities, totals for Fiscus card spend |
| `registers/fiscus_balance_entities.csv` | — | Header-only until Finance confirms the entity for each Wise balance (WTW_FISCUS_INTEGRATION F2) |
| `registers/business_unit_mappings.csv` | — | Header-only until Finance approves mappings (RECONCILIATION_INTEGRATION §9) |

Questions that block further work: [QUESTIONS_FOR_NICKO_AND_SUZYN.md](docs/Profit_Centres_AI_Reference_Pack/QUESTIONS_FOR_NICKO_AND_SUZYN.md) (items marked ★).
