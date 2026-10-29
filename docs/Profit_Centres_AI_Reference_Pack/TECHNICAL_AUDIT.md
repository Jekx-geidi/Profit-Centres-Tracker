# Profit Centres: technical audit

**Date:** 2026-10-26
**Author:** Reil Jake Engaña (LLM-assisted discovery)
**Repo audited:** https://foundry.scale.au/paul/profit-centres, `main` at `d1a232c`
**Status:** Discovery only. Nothing was built, changed in Plane, or changed in any finance system.

Each finding carries one of three tags:

- **[V] Verified:** observed directly in a repo, Plane record or tool output, with the source named.
- **[A] Assumption:** inferred, not yet confirmed by the owner.
- **[R] Recommendation:** a proposal that still needs review.

---

## 1. Repository inspection

### 1.1 What the repository contains

| Item | Present | Evidence |
|---|---|---|
| `HANDOVER.md` | Yes | [V] Committed by Paul Ryan, 2026-10-26 09:58 (+08:00), commit `d1a232c` |
| `cost-center-and-transaction-allocation-brief.md` | Yes | [V] Committed by Paul Ryan, 2026-10-26 09:52, commit `aaf1626` |
| `README.md` | **No** | [V] `git ls-files` lists 2 files only |
| Source code (any language) | **No** | [V] |
| Project configuration (`package.json`, `pyproject.toml`, etc.) | **No** | [V] |
| API integrations | **No** | [V] |
| Database schema / migrations | **No** | [V] |
| MCP configuration | **No** | [V] |
| `.env.example` / environment variable docs | **No** | [V] |
| Tests | **No** | [V] |
| CI configuration | **No** | [V] |
| `geidi.yaml` manifest (Registry convention) | **No** | [V]. `paul/geidi-mcp/CLAUDE.md` says capability code lives "in its own governed repos (with a `geidi.yaml` manifest)" |

**Conclusion [V]:** the repository holds two Markdown documents and no code. It defines intent and guardrails. It has no technology stack yet.

### 1.2 Repository access

- [V] Anonymous HTTPS `git ls-remote` and `git clone` worked from this workstation. The web UI redirects to `/users/sign_in`. Either the repo allows git reads to authenticated users through a cached Git Credential Manager login, or it is readable more widely than "private" suggests. **[R]** Paul should confirm which. The handover calls the repo private.
- [V] `https://foundry.scale.au/paul/geidi-mcp` is also readable. It holds the program initiation record that `HANDOVER.md` cites. It was cloned read-only to a scratch folder for reference and is not vendored here.
- [V] Not found on Foundry under any guessed path: `paul/msp`, `paul/reconcillybot`, `paul/cillybot`, `rey/reconcillybot`, `nicko/reconcillybot`. The `msp/geidi-mcp/program/INITIATION-REPORT.md` path in `HANDOVER.md` corresponds to `paul/geidi-mcp/program/INITIATION-REPORT.md` on Foundry.
- [V] The ReconcillyBot / CillyBot source repository was **not located**. See section 3.

### 1.3 Technology stack and architecture

**Profit Centres itself:** none yet [V].

**Surrounding Geidi estate that Profit Centres will depend on.** Facts come from Plane and `paul/geidi-mcp`. Nothing below was executed against production.

| Component | What it is | Evidence |
|---|---|---|
| MCP Gateway / Registry (`janus.scale.au`) | Front door for every MCP server. Keycloak identity, per-zone tool allowlists, Connected Accounts for OAuth | [V] `paul/geidi-mcp/program/INITIATION-REPORT.md` decision 1. [V] GEIDIMCP-46 comment 2026-10-05 (reconnect via janus Connected Accounts) |
| Xero MCP servers | `xero-mcp-geidi-it-services`, `xero-mcp-geidi-pty-ltd`, `xero-mcp` (JAB), plus Zanovar. Built on a third-party `xero-mcp-server` package with custom gateway tools in `docker/xero-mcp/gateway.mjs` | [V] GEIDIMCP-46 comments 2026-10-05, 2026-10-12 and 2026-10-13. The gateway source was **not** inspected (repo not located) |
| Finance zone `xero-finance-readonly` | Role-scoped access. `list-bank-transactions` is allow-listed for Suzyn only, enforced in code since 2026-10-14 | [V] GEIDIMCP-46 comments 2026-10-12 (Wayne) and 2026-10-14 (deployment) |
| ConnectWise Postgres mirror | Replicated ConnectWise DB read through Octelium `cw-data-readers`. Consumers: BrightGauge, ConnectWise MCP, SD Ops Hub | [V] `paul/geidi-mcp/HANDOFF.md` (2026-09-27) |
| IT Portal (Junrey) | Next.js + Supabase, in production. Its CRM module (`CrmClient`, `CrmSubscription`, billing reconciliation) is not yet switched on | [V] `paul/geidi-mcp/CLAUDE.md`. [V] GEIDIMCP-96 description |
| Omega | Vocabulary authority. `geidi` tenant holds governed terms | [V] Plane module "5. Trinity / Omega / Registry Alignment". [V] GEIDIMCP-48 |
| WTW (Wise Transaction Workflow) | n8n + Supabase (`business_units` table, `claim_wise_review_batch`, RLS hardened) + Teams adaptive cards. Wise transaction categorisation by business unit | [V] Plane project WTW, items WTW-78…102 |
| Plane | Work tracking and the publishing surface for the v0 cost review | [V] |

---

## 2. Existing capability analysis

Each capability is classified against **the profit-centres repo** and, separately, against **the wider estate**. The repo implements nothing, so every capability is "Not Implemented" there. The estate column shows what can be reused.

| # | Capability | In `profit-centres` repo | In wider Geidi estate | Evidence |
|---|---|---|---|---|
| 1 | Expense retrieval | Not Implemented | **Partially Implemented** | [V] GEIDIMCP-46: v0 built 2026-10-01 from 643 Xero bill lines (70 suppliers, 31 recurring) for the two Geidi orgs via the gateway. Re-run 2026-10-12: Geidi IT Services complete (1,818 invoices); Geidi Pty Ltd stopped at page 433, so coverage only reaches back to 18 Dec 2025. Bank transactions and spend-money are not retrieved. [V] Output referenced as `output/cost-review-v0.csv` plus a workbook, **location not verified** |
| 2 | Xero MCP integration | Not Implemented | **Implemented, with known defects** | [V] Working tools: `list-invoices`, `list-contacts`, `list-accounts`, `list-tracking-categories`, `list-repeating-invoices` (custom, deployed 2026-09-28), `list-organisation-details`. Defects: no invoice date filter, P&L ignores date ranges, token expiry on runs over 30 minutes, `list-bank-transactions` errors and is restricted to Suzyn |
| 3 | Supplier and recurring-expense classification | Not Implemented | **Partially Implemented** | [V] v0 classifies recurring vs one-off by distinct months a supplier appears in. It excludes withholding tax (account 2-101) and flags self-billing. Internal vs customer pass-through is **not** asserted and is waiting on Marge/Suzyn (GEIDIMCP-46 comments 2026-10-01 and 2026-10-14) |
| 4 | Expense ownership mapping (named individual) | Not Implemented | **Not Implemented** | [V] No owner column exists in any artefact found. GEIDIMCP-47 (supplier ↔ system ↔ owner/team) is in Backlog, target 2026-10-10, overdue |
| 5 | Monthly approval workflow | Not Implemented | **Partially Implemented (different scope)** | [V] WTW sends Teams adaptive cards for Wise transaction categorisation, with a one-active-card guard and a five-item cap (WTW-97). [A] This is ReconcillyBot ("CillyBot"), not yet confirmed with Nicko. It categorises *transactions* daily. It does not approve *recurring expenses* monthly |
| 6 | Recurring approval rules ("keep approving for 6 months") | Not Implemented | **Not Implemented** | [V] Not found in any ticket, repo or spec reviewed |
| 7 | Cost-centre management | Not Implemented | **Not Implemented (decision pending)** | [V] GEIDIMCP-48 (Nicko, Backlog, target 2026-10-16, overdue) must decide adopt/defer/reject first. [V] WTW has its own `business_units` list (WTW-75 S-03 "Decide the real Business Unit list", WTW-80 B-03 seeding, **assigned to Reil Jake**). That is a second, competing list. See the gap analysis |
| 8 | Customer revenue matching | Not Implemented | **Not Implemented (seams identified)** | [V] GEIDIMCP-96 (support consumed vs billed per client) is in Backlog, blocked by GEIDIMCP-94/53/50. [V] IT Portal CRM reconciliation "auto-checks only about a quarter of billing lines" (quoted in GEIDIMCP-96 from `docs/CRM_PROJECT.md`, not inspected directly) |
| 9 | ConnectWise integration | Not Implemented | **Implemented (read path)** | [V] ConnectWise Postgres mirror and ConnectWise MCP exist. [V] Octelium 401 blocked access from 2026-09-18 (`HANDOFF.md`, 2026-09-27). **Current status cannot be verified** |
| 10 | Microsoft Entra licence mapping | Not Implemented | **Not Implemented** | [V] GEIDIMCP-11 (Entra apps/SSO export, **assigned to Reil Jake**) is **Blocked**, target 2026-09-24. Licence SKU/seat counts are not in its scope as written |
| 11 | Profit and margin reporting | Not Implemented | **Not Implemented** | [V] No artefact found. [V] `list-profit-and-loss` cannot produce period P&L (GEIDIMCP-46 comment 2026-10-13) |
| 12 | Audit logging | Not Implemented | **Partially Implemented (gateway layer)** | [A] The gateway logs MCP calls ("every call logged", PLUGIN project description). Not inspected. [V] The S-01 register records approved sensitive-data reads (Wayne, 2026-10-12). No business-decision audit trail (who approved which expense) exists |
| 13 | Authentication and authorisation | Not Implemented | **Implemented (gateway)** | [V] Keycloak at the gateway, per-user Xero OAuth via Connected Accounts, per-tool caller allowlist for bank transactions. [V] Identity seam between Registry OAuth, gateway Keycloak and Authentik is open (GEIDIMCP-31 per `INITIATION-REPORT.md`) |

---

## 3. Existing Geidi-MCP work (GEIDIMCP-46/47/48)

All three tickets sit in Plane project GEIDIMCP, module "6. Finance tracer bullet". The data was read on 2026-10-26.

### GEIDIMCP-46 [X-01]: recurring outgoing-cost table

- **State [V]:** In Progress. Owner Gina Gamboa. Target 2026-10-12, overdue. High priority.
- **Delivered [V]:**
  - v0 table: 70 suppliers / 31 recurring from 643 bill lines across Geidi IT Services and Geidi Pty Ltd.
  - Per-currency monthly totals, deliberately not FX-converted.
  - A tool-gap register.
  - `list-repeating-invoices` custom tool deployed.
  - `list-bank-transactions` added, then restricted.
  - Evidence comment listing the servers and tools used.
- **Not delivered [V]:**
  - Full 12-month coverage for Geidi Pty Ltd.
  - Bank, card and direct-debit spend.
  - Internal vs pass-through validation (waiting on Suzyn/Marge).
  - JAB and Zanovar are out of scope per the 2026-10-08 ruling, although Excel-based rows exist.
- **Standing direction [V] (Paul, 2026-10-13):** stop exhaustive scans. Finish v0 from the evidence already gathered and label gaps as incomplete. GEIDIMCP-103 carries the strategic fix.
- **Reusable for Profit Centres:** the supplier table (once its location is confirmed), the classification rules, the tool-gap register, and the privacy rulings (no staff pay or card detail in Plane or repos).

### GEIDIMCP-47 [X-02]: supplier ↔ system ↔ owner ↔ Entra seats

- **State [V]:** Backlog. Owner Christine Martonia. Target 2026-10-10, overdue.
- **Blocked by [V]:** X-01 (GEIDIMCP-46) and D-04 (GEIDIMCP-11, Reil Jake's Entra export, itself Blocked).
- **Overlap [V]:** this ticket *is* Profit Centres requirement 3 ("an operational system, team or cost centre") and part of requirement 1 (named owner). Profit Centres must not run a parallel version of it.

### GEIDIMCP-48 [X-03]: evidence-based cost-centre decision

- **State [V]:** Backlog. Owner Rey Nicko Santos. Target 2026-10-16, overdue.
- **Decision scope [V]:** adopt/defer/reject. Mechanism = Xero tracking categories, definition = Omega `geidi` tenant term, mapping = ArchiMate business actors. Acceptance includes "no other list of cost centres exists outside Xero/Omega/the model".
- **Implication [V]:** the Profit Centres "centre register" cannot be built as a separate source of truth until this decision exists. WTW's `business_units` table already conflicts with that acceptance criterion.

### Related work found

| Ticket / project | Relevance | State |
|---|---|---|
| GEIDIMCP-49 [X-01a] AI/LLM spend | Child of 46. One recurring-cost category | In Progress, Christine, target 2026-10-13 |
| GEIDIMCP-103 Xero → PostgreSQL read-replica spike | The data-layer fix Profit Centres needs for reliable 12-month history | Backlog, **unassigned** |
| GEIDIMCP-96 [SDH-08] support consumed vs billed | First cost-to-revenue join (labour side) | Backlog, blocked |
| GEIDIMCP-11 [D-04] Entra export | Prerequisite for licence seat reconciliation | **Blocked**, Reil Jake |
| WTW project | Wise categorisation by business unit, adaptive cards, Supabase | Active (S-01 Wise API access in progress 2026-10-23) |
| RECONCILE "Reconciliations One Piece Flow" | Same Wise-categorisation idea | **403: not readable by this account** |
| FR "Finance Recurring", FDA2 "Finance Dispatch Automation", WARRICHECK | Named in `HANDOVER.md` as overlap candidates | **403: not readable by this account** |
| MAS "Monthly Audit System" | Reconciles ConnectWise billed users vs Managed Users Reports. A licence-revenue reconciliation precedent | Not inspected beyond the project description |

---

## 4. Blockers to the audit itself

1. **ReconcillyBot / CillyBot source not located.** The ownership split cannot be grounded in its code. Needed: the repo URL from Nicko.
2. **Plane 403** on RECONCILE, FR, FDA2 and WARRICHECK. Needed: project membership for Reil Jake, or a summary from the project owners.
3. **v0 cost-review output location unknown** (`output/cost-review-v0.csv` and the workbook). Needed: the path or repo from Gina/Christine.
4. **Xero MCP gateway source** (`docker/xero-mcp/gateway.mjs`) not located. Needed for the integration assessment to move from "reported" to "verified".
5. **Teams "Profit-Centres" chat** is not accessible from this session. Any decisions recorded only there are not reflected here.

Safe steps to clear 1–4: ask in the Profit-Centres Teams chat. Request read-only (Reporter/Guest) access, never write. No credential needs to be shared.
