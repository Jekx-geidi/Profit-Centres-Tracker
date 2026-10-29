# Profit Centres

A thin layer of registers, rules and joins over systems Geidi already runs. It owns four things nobody else does: the expense **owner register**, **approval rules and decisions**, **cost → revenue links**, and the **exception queue**. It owns nothing that already has an authority (Xero, Omega, ConnectWise, Entra, the MCP gateway).

Background, scope and open decisions: [docs/Profit_Centres_AI_Reference_Pack/](docs/Profit_Centres_AI_Reference_Pack/00_READ_FIRST.md) (kept unchanged). Field definitions: [docs/DATA_CONTRACT.md](docs/DATA_CONTRACT.md). Fiscus and the Reconciliation System: [docs/RECONCILIATION_INTEGRATION.md](docs/RECONCILIATION_INTEGRATION.md).

## Guardrails

- **Read-only.** Nothing here writes to Xero, ConnectWise, Entra, Omega or Plane. The run manifest records `live_system_calls: []`.
- **No re-scanning Xero history.** Input is the GEIDIMCP-46 v0 export. Full history waits on the GEIDIMCP-103 replica.
- **No owner is inferred.** Owners come only from `registers/owners.csv`, with evidence. Unowned spend goes to the exception queue.
- **No heuristic is a hard link.** Only `direct_id` / `procurement_link` with a source ID and evidence count.
- **No bank line is an expense.** Reconciliation imports are classified (payment, potential expense, transfer, credit, uncertain match, exception) and every row is kept in the audit file. Matching is the reconciliation source's job, never guessed here.
- **Decisions are append-only.** History is never edited; a changed mind is a new row.
- **No staff pay, card detail or credentials** in the repo or outputs. `outputs/` is gitignored until Suzyn rules on data handling.

## Run

```sh
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"   # Windows; use .venv/bin/python elsewhere

# Check the registers (use as a PR check; --previous-registers also proves decisions were only appended)
.venv/Scripts/python -m profit_centres validate --previous-registers path/to/registers-before

# Build outputs for one approval month (--reconciliation is optional and repeatable)
.venv/Scripts/python -m profit_centres run --v0 path/to/cost-review-v0.csv --period 2026-10 --baseline-start 2025-10-01 \
    --reconciliation path/to/reconciliation-export.csv

.venv/Scripts/python -m pytest
```

`run` stops without writing anything if a register has errors. It writes to `outputs/`:

| File | Content |
|---|---|
| `expense_ledger.csv` | Canonical lines with stable `line_id`, original coding preserved |
| `supplier_accounts.csv` | One row per supplier per entity |
| `coverage.md` | Per-entity date range and totals, with gaps against `--baseline-start` |
| `exception_queue.csv` | Unowned, conflicting, low-confidence, orphan withholding tax, unlinked revenue, decisions needing a person, bank lines needing a person |
| `revenue_link_status.csv` | Each register link classed hard or candidate |
| `approval_pack_<YYYY-MM>.md` | One section per owner: to review (with the effective decision), covered by a standing rule, changes vs last month |
| `reconciliation_classification.csv` | With `--reconciliation`: every imported row and version, its class and reason |
| `reconciliation_summary.md` | With `--reconciliation`: totals per class for current records; conflicts and superseded versions counted, never summed |
| `run_manifest.json` | Inputs and outputs with SHA-256, operator, parameters |

Re-running on the same inputs gives byte-identical files (except the manifest's `run_at`).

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
| `allocations.py` | brief §4 | Split engine done. No drivers chosen |
| `revenue.py` | 3.4 (register side) | Validation and hard/candidate classing done. Automatic matching blocked on ConnectWise access (3.2) and GEIDIMCP-94 |
| `audit.py` | 5.3 | Done |
| `sources/xero.py` | 1.6 / GEIDIMCP-103 | Blocked: raises `SourceBlocked` |
| `sources/cw_mirror.py` | 3.2 | Blocked: Octelium access |
| `sources/entra.py` | 2.4 | Blocked: GEIDIMCP-11 |
| `sources/fiscus.py` | — | Blocked: read path not agreed with Nicko (RECONCILIATION_INTEGRATION §5) |

Questions that block further work: [QUESTIONS_FOR_NICKO_AND_SUZYN.md](docs/Profit_Centres_AI_Reference_Pack/QUESTIONS_FOR_NICKO_AND_SUZYN.md) (items marked ★).
