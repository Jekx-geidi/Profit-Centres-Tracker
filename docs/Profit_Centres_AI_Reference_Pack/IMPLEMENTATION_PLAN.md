# Profit Centres: implementation plan

**Date:** 2026-10-26. **Status:** proposed, for review. Not started.
Tags: **[V]** verified, **[A]** assumption, **[R]** recommendation.
Complexity scale: **S** ≤ 2 days, **M** 3–5 days, **L** 1–2 weeks, **XL** > 2 weeks (one developer, LLM-assisted).

Readiness labels:

- **READY:** can be coded now. No approval or new access needed.
- **NEEDS ACCESS:** technical access or data handover required.
- **NEEDS APPROVAL:** a management, finance or security decision is required.

---

## Phase 0: Discovery and stakeholder alignment

| Task | Deliverable | Depends on | Size | Readiness |
|---|---|---|---|---|
| 0.1 Review this audit pack with Paul, Nicko, Suzyn | Comments / corrections on these six docs | None | S | READY |
| 0.2 Agree CillyBot ↔ Profit Centres split (see [INTEGRATION_MATRIX.md §7](INTEGRATION_MATRIX.md#7-reconcillybot--profit-centres-responsibility-matrix)) | Split posted in the Teams "Profit-Centres" chat | Nicko | S | NEEDS APPROVAL |
| 0.3 Create Plane module "Profit Centres" in GEIDIMCP. Decide whether 46/47/48 move or link | Module + links | 0.2 | S | NEEDS APPROVAL (Reil Jake to create, per HANDOVER. Not done in this audit) |
| 0.4 Obtain the v0 cost-review output (`cost-review-v0.csv` + workbook) and its recipe | Files located, access granted | Gina / Christine | S | NEEDS ACCESS |
| 0.5 Locate the ReconcillyBot repo. Get Plane read access to RECONCILE, FR, FDA2, WARRICHECK | Access or owner summaries | Nicko / project owners | S | NEEDS ACCESS |
| 0.6 Entity-scope and pilot ruling for Profit Centres | Written ruling | Paul / Suzyn | S | NEEDS APPROVAL |
| 0.7 Reconcile the WTW `business_units` list (WTW-75/80) with GEIDIMCP-48 | Agreement that one list exists | Nicko, Kristel, Reil Jake | S | NEEDS APPROVAL |

**Acceptance:** split agreed and posted; module exists; v0 files in hand; entity scope ruled.
**Blockers:** Suzyn availability (was on leave 8–14 Oct); 403s on related projects.

## Phase 1: Expense inventory and read-only retrieval

**Principle:** consume GEIDIMCP-46. Do not re-pull history.

| Task | Deliverable | Depends on | Size | Readiness |
|---|---|---|---|---|
| 1.1 Repo scaffold: README, `geidi.yaml`, `pyproject.toml`, `.env.example` (names only), test harness, gitignore for outputs | Runnable empty package + CI-less test run | None | S | **READY** |
| 1.2 Canonical `ExpenseLine` / `SupplierAccount` model + stable `line_id` scheme + schema doc | `model.py`, `docs/profit-centres/DATA_CONTRACT.md` | 1.1 | S | **READY** |
| 1.3 v0 loader: read the cost-review export into canonical records. Keep original coding. Exclude withholding tax (2-101) into its own column as v0 does | `sources/cost_review_v0.py` + fixture tests built from a synthetic sample | 1.2, 0.4 for real data | M | **READY** on synthetic fixtures. Real run needs 0.4 |
| 1.4 Ledger builder + coverage report (per entity: date range covered, row counts, known gaps from the GEIDIMCP-46 tool-gap register) | `expense_ledger.csv`, `coverage.md` | 1.3 | S | READY after 1.3 |
| 1.5 Supplier-account dedup view (multiple billing accounts per supplier across entities) | `supplier_accounts.csv` | 1.3 | S | READY after 1.3 |
| 1.6 Track GEIDIMCP-103 replica spike. Offer the data contract from 1.2 as an input | Comment on GEIDIMCP-103 | 1.2 | S | READY (commenting in Plane is Reil Jake's call) |

**Deliverables:** reproducible ledger with stable IDs and a coverage statement.
**Acceptance:**
- Re-running on the same input gives byte-identical output.
- Every row carries `source_system` + `source_id`.
- Row and total counts reconcile to the v0 table.
- Gaps are labelled per entity.

**Blockers:** v0 file location. Geidi Pty Ltd coverage only back to 18 Dec 2025 (accept and label).

## Phase 2: Expense ownership and system mapping

| Task | Deliverable | Depends on | Size | Readiness |
|---|---|---|---|---|
| 2.1 `registers/owners.csv` format + validator (owner UPN, subject, evidence, confidence, dates, `centre_ref` nullable) | Register + validation tests | 1.2 | S | **READY** |
| 2.2 Owner application + exception queue (unowned, low-confidence, conflicting) | `owners.py`, `exception_queue.csv` | 2.1, 1.4 | M | READY after 1.4 |
| 2.3 First owner proposals for the 31 recurring suppliers, with evidence | Populated register **for review**, not authoritative | 2.2, GEIDIMCP-47 outputs if available | M | NEEDS APPROVAL (owners must confirm. Authority not inferred from title) |
| 2.4 Unblock GEIDIMCP-11. Extend its scope to licence SKUs (`subscribedSkus`, `assignedLicenses`) | Approved read-only Graph access | Ivan, Evgeny | S | NEEDS APPROVAL |
| 2.5 Entra licence reconciliation: seats bought vs assigned vs active per SKU | `licence_reconciliation.csv` feeding GEIDIMCP-47 | 2.4 | M | NEEDS ACCESS |
| 2.6 Join to GEIDIMCP-47's supplier ↔ system output. Do not re-derive it | Owner register references system IDs | GEIDIMCP-47 | S | Blocked on 47 |

**Acceptance:** every recurring supplier line has a confirmed owner, an exception with the information needed, or a "not owned (group cost)" ruling.
**Blockers:** GEIDIMCP-47/48 overdue. GEIDIMCP-11 Blocked.

## Phase 3: Evidence-based cost-to-revenue linking

| Task | Deliverable | Depends on | Size | Readiness |
|---|---|---|---|---|
| 3.1 Pick one pilot product line: Microsoft CSP licences (Paul's $4 → $5 example) | Scope note | 0.6 | S | NEEDS APPROVAL |
| 3.2 Confirm ConnectWise mirror access (Octelium `cw-data-readers`) and whether agreement additions and procurement tables are replicated | Access + table inventory | Ivan, Joshua | S | NEEDS ACCESS |
| 3.3 Client key decision (ConnectWise company ↔ Xero contact ↔ IT Portal `CrmClient`) | Junrey's ruling on GEIDIMCP-94 | Junrey | S | NEEDS APPROVAL |
| 3.4 Link evaluator: distributor bill line → ConnectWise procurement/agreement addition → customer invoice line. Classify each link as hard (shared ID), candidate (heuristic) or none | `revenue.py`, `revenue_links.csv`, tests | 3.2, 3.3, 1.4 | L | NEEDS ACCESS |
| 3.5 Pilot margin table for the product line, with every unmatched line in the exception queue | `margin_pilot_<period>.csv` | 3.4 | M | Restricted audience until 5.4 ruling |
| 3.6 Coordinate with GEIDIMCP-96 (labour consumed vs billed) rather than building a second labour join | Link | GEIDIMCP-96 | S | Blocked on 96 |

**Acceptance:** for the pilot, every cost line is either hard-linked to a revenue line (shared source ID) or in the exception queue with a reason. No heuristic match is reported as a hard link.
**Blockers:** Octelium access. GEIDIMCP-94. Unknown replication coverage.

## Phase 4: Monthly approval workflow integration

| Task | Deliverable | Depends on | Size | Readiness |
|---|---|---|---|---|
| 4.1 Approval rule model + evaluator (validity window, amount tolerance, revocation, never auto-approve increases beyond tolerance) | `approvals.py` + rule tests | 1.2, 2.1 | M | **READY** (pure logic, fixture-tested) |
| 4.2 Monthly approval pack per owner (lines due, lines auto-approved by rule, changes vs last month) | `approval_pack_<YYYY-MM>.md` | 4.1, 2.2 | S | READY after 2.2 |
| 4.3 Approval channel decision: (a) CillyBot digest card, one per owner per month, or (b) Plane page sign-off comment for the MVP | Decision | 0.2 | S | NEEDS APPROVAL |
| 4.4 Integration: hand the pack to CillyBot and import decisions (append-only CSV for the MVP) | Adapter + import | 4.3, CillyBot repo | M | NEEDS ACCESS |
| 4.5 Pilot one month with 2–3 owners | Completed decisions file + feedback | 4.4 | S | NEEDS APPROVAL |

**Acceptance:** each owner receives one item per month (not one card per line). Every decision is recorded with owner, time, channel and rule. Standing rules measurably reduce items in month 2.
**Blockers:** CillyBot ownership and repo. Owner confirmations from phase 2.

## Phase 5: Reporting and validation

| Task | Deliverable | Depends on | Size | Readiness |
|---|---|---|---|---|
| 5.1 Monthly review page generator (Plane page body from outputs: coverage, unowned spend, approvals, exceptions) | Generated Markdown/HTML | 1–4 | S | READY after inputs exist |
| 5.2 Reconciliation checks: ledger totals vs Xero per entity per month (via replica once available) | `reconciliation.md` with pass/fail | GEIDIMCP-103 or v0 | M | Partially READY |
| 5.3 Run manifest per execution (inputs, hashes, tool calls, date, operator) | `run_manifest.json` | 1.1 | S | **READY** |
| 5.4 Transparency ruling for margin data (Paul said costs are open, 2026-09-23. Margin not addressed) | Ruling | Paul | S | NEEDS APPROVAL |
| 5.5 Finance sign-off of a full monthly cycle | Suzyn's comment | 5.1–5.2 | S | NEEDS APPROVAL |
| 5.6 Migration to the replica schema (only once GEIDIMCP-103 is accepted) | `profit_centres` schema + views via financial MCP | GEIDIMCP-103 | L | NEEDS APPROVAL |

**Acceptance (completion standard, from the brief):**
- Every in-scope line is attributed or in the exception queue.
- Every centre has an owner or an explicit gap.
- Every allocation is reproducible.
- No live finance-system change has been made.

---

## Ready to code now (no approval or new access)

1. 1.1 Repo scaffold
2. 1.2 Canonical data contract + stable ID scheme
3. 1.3 v0 loader against **synthetic** fixtures
4. 2.1 Owner register format + validator
5. 4.1 Approval-rule evaluator (pure logic)
6. 5.3 Run manifest

Committing or pushing any of this still needs Reil Jake's explicit go-ahead. Nothing in this plan writes to Xero, ConnectWise, Entra, Omega or Plane.

## Requires approval or access

0.2, 0.3, 0.6, 0.7, 2.3, 2.4, 3.1, 3.3, 4.3, 4.5, 5.4, 5.5, 5.6 (approval); 0.4, 0.5, 2.5, 3.2, 3.4, 4.4 (access).
