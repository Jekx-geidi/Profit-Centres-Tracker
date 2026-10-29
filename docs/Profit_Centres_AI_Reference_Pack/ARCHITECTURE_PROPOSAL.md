# Profit Centres: architecture proposal

**Date:** 2026-10-26. **Status:** proposal for review by Paul, Nicko and Suzyn. Not approved.
Tags: **[V]** verified, **[A]** assumption, **[R]** recommendation.

## 1. Design position

**[R] Profit Centres is a thin layer of registers, rules and joins over systems Geidi already runs. It is not a new application.**

It owns four things nobody else owns today:

1. **Owner register.** Who is accountable for each recurring expense (or supplier account), with evidence and effective dates.
2. **Approval rules and decisions.** Monthly approvals and standing rules ("approve for 6 months"), as an immutable record.
3. **Cost → revenue links.** Evidence-backed joins from a purchase line to the customer revenue line it funds.
4. **Exception queue.** Everything not yet attributable, kept visible.

It owns **nothing** that already has an authority:

| Concern | Authority (do not duplicate) | Evidence |
|---|---|---|
| Financial transactions | Xero | [V] |
| Cost-centre definitions and the centre set | Omega `geidi` tenant + Xero tracking categories, per GEIDIMCP-48 | [V] GEIDIMCP-48 acceptance criteria |
| Systems and their owners | Angel's ArchiMate model / Registry, via GEIDIMCP-47 | [V] |
| Tickets, agreements, time | ConnectWise (via the mirror) | [V] |
| Identity, licences | Entra | [V] |
| Agent access, identity, logging | MCP Gateway | [V] |
| Reconciliation of bank/card transactions | ReconcillyBot / WTW | [A] pending the split with Nicko |

## 2. Does the MVP need a frontend, backend or database?

| Layer | MVP need | Reasoning |
|---|---|---|
| **Frontend** | **No** | Outputs are tables for a handful of reviewers (Paul, Suzyn, Nicko, owners). A Plane page or SharePoint workbook is enough, and the v0 cost review already publishes this way. Approval UX, if needed, reuses Teams adaptive cards (CillyBot/WTW). GEIDIMCP-46 and Paul's 2026-10-13 direction both say "no dashboard" |
| **Backend service** | **No** | Monthly cadence, small volume (≈70 suppliers, ≈31 recurring per v0). Reproducible scripts run on demand or on a schedule cover it. No always-on API is needed until approvals are captured interactively |
| **Database** | **No for MVP. Yes later, but not a new one** | The registers are small and change rarely. Version-controlled CSV/YAML gives review, diff and history (git log = audit trail) at zero running cost. Once GEIDIMCP-103 delivers the Xero → Postgres replica, Profit Centres tables move into a `profit_centres` schema **in that database**. No separate database is created |
| **MCP server** | **No new server** | Reads go through the existing Xero MCPs and later the replica's governed financial MCP. If agents need to query Profit Centres data, expose read-only views through that same financial MCP |

**[R] Answer: yes, a useful MVP can be delivered with reproducible scripts, version-controlled registers and existing MCP tools. The only interactive piece (approvals) reuses CillyBot's card flow if Nicko agrees. Otherwise approvals start as a monthly signed review of the published table.**

## 3. MVP architecture

```
                 read-only                          read-only
  Xero ──(gateway Xero MCP / later replica)──┐   ┌── Entra (Graph, GEIDIMCP-11)
                                             ▼   ▼
  v0 cost review export (GEIDIMCP-46) ──► [ profit-centres repo: scripts ] ◄── ConnectWise mirror (Octelium)
                                             │        ▲
                                             │        │ reads/writes (PR-reviewed)
                                             │   registers/ (CSV/YAML in git)
                                             │     owners, rules, revenue_links,
                                             │     centre_refs (pointers to Omega/Xero only)
                                             ▼
                         outputs/ (generated, not hand-edited)
                           expense_ledger.csv  · exception_queue.csv
                           approval_pack_<YYYY-MM>.md  · licence_reconciliation.csv
                                             │
                     ┌───────────────────────┴───────────────────────┐
                     ▼                                               ▼
        Plane page (module "Profit Centres")            CillyBot / WTW adaptive card
        monthly review + evidence comment               (one digest card per owner/month)
                                                                     │
                                                    decision export ─┘──► registers/approvals/<YYYY-MM>.csv
```

### 3.1 Repository layout (proposed, nothing created yet)

```
profit-centres/
  README.md                     how to run, data sources, guardrails
  geidi.yaml                    Registry manifest (per estate convention)
  pyproject.toml                [A] Python; confirm team preference
  src/profit_centres/
    sources/                    one module per source; read-only adapters
      cost_review_v0.py         loads the GEIDIMCP-46 export (no re-scan)
      entra_licences.py         Graph read-only (after GEIDIMCP-11 approval)
      cw_mirror.py              SQL views via Octelium (after access confirmed)
    model.py                    canonical records (see 3.2)
    ledger.py                   build expense ledger + stable IDs
    owners.py                   apply owner register, emit exceptions
    approvals.py                apply standing rules, build monthly pack
    revenue.py                  cost→revenue link evaluation
  registers/                    human-maintained, PR-reviewed
    owners.csv
    approval_rules.csv
    revenue_links.csv
    approvals/2026-11.csv       decisions, append-only
  outputs/                      generated; gitignored or committed per Suzyn's data rules
  tests/                        fixture-based; no live calls in CI
  .env.example                  variable names only, no values
```

### 3.2 Canonical records

| Record | Key fields | Notes |
|---|---|---|
| `ExpenseLine` | `line_id` (stable), `source_system`, `source_id`, `entity`, `supplier`, `account_code`, `description`, `amount`, `currency`, `date`, `tracking`, `recurring_class`, `internal_or_passthrough` | `line_id` derived from `source_system` + `entity` + `source_id` + line index. Never from row order. Original coding is preserved (brief §3) |
| `SupplierAccount` | `supplier`, `entity`, `billing_account_ref`, `vendor_login_identity` | Covers the "3 Plane / 2 BPM Lux accounts" case (GEIDIMCP-46 AC additions accepted 2026-09-28) |
| `OwnerAssignment` | `subject` (supplier account or line pattern), `owner_upn`, `centre_ref`, `evidence`, `confidence`, `effective_from/to`, `assigned_by` | Owner identity checked against Entra. Authority is never inferred from job title (brief guardrail) |
| `CentreRef` | `omega_term_id`, `xero_tracking_option` | Pointer only. The list itself lives in Omega/Xero (GEIDIMCP-48) |
| `ApprovalRule` | `rule_id`, `owner_upn`, `subject`, `max_amount`, `currency`, `tolerance_pct`, `valid_from/to`, `created_by`, `revoked_at` | "Keep approving for 6 months" = `valid_to` + tolerance. A rule never covers amount increases beyond tolerance |
| `ApprovalDecision` | `period`, `line_id` or `subject`, `owner_upn`, `decision` (approved / queried / rejected / auto-approved-by-rule), `rule_id`, `decided_at`, `channel` | Append-only |
| `RevenueLink` | `cost_line_id`, `revenue_source` + `revenue_source_id`, `customer_key`, `method` (direct ID / procurement link / agreement addition / manual), `confidence`, `evidence` | Only `direct ID` or `procurement link` count as "hard link" (Paul's requirement). Others stay as candidates |
| `Exception` | `subject`, `reason`, `information_needed`, `raised_at`, `owner` | Required by the brief's completion standard |

### 3.3 Later state (after GEIDIMCP-103)

- **[R]** The registers become tables in a `profit_centres` schema in the replica Postgres, with the same columns. Git-history audit is replaced by append-only tables plus `created_by` / `created_at`.
- **[R]** Read-only views (`v_expense_ledger`, `v_unowned_spend`, `v_monthly_approvals`, `v_margin_by_customer`) are exposed through the governed financial MCP, with the same per-role restrictions (no staff pay, no card detail).
- **[R]** Approval capture moves from CSV import to the CillyBot callback writing into `approval_decision`.

## 4. Quality attributes

| Attribute | How it is met |
|---|---|
| Maintainability | One small repo. No services to run. Source adapters isolated. Fixture-based tests |
| Security | Read-only everywhere. No new credentials for the MVP (it uses the v0 export and the owners' existing gateway roles). Secrets only in the approved vault. `.env.example` lists names only. No staff pay or card detail in outputs (Wayne's conditions, 2026-10-12) |
| Traceability | Every output row carries `source_system` + `source_id`. Registers are PR-reviewed. Approvals are append-only. Each run records its inputs (file hashes, tool names, run date) |
| Read-only discovery | No writes to Xero, ConnectWise, Entra or Omega from this repo. Omega registration is done by Wayne through GEIDIMCP-33's procedure |
| Existing infrastructure | Gateway, Xero MCPs, ConnectWise mirror, Plane, Teams/CillyBot, and the future GEIDIMCP-103 replica |
| Minimal operating cost | Nothing always-on. Runs monthly on a workstation or an existing runner |
| Reliable financial data | Never re-scans Xero history through MCP (Paul, 2026-10-13). Uses the v0 export now and the replica later. Coverage gaps are labelled, not hidden |

## 5. Rejected alternatives

| Alternative | Why not |
|---|---|
| New web app (Next.js + Supabase) for Profit Centres | Duplicates WTW/CillyBot and IT Portal stacks. No user need yet beyond a table and a card |
| New Profit Centres MCP server | Duplicates the gateway Xero MCPs and the planned financial MCP (GEIDIMCP-103) |
| Own cost-centre list in Profit Centres | Violates GEIDIMCP-48 acceptance ("no other list outside Xero/Omega/the model") |
| BigQuery warehouse | Paul ruled it out as the first choice at this scale (2026-10-13) |
| Exhaustive MCP paging to rebuild history monthly | Shown to fail at around 433 pages (GEIDIMCP-46, 2026-10-12). Paul has stopped it |

## 6. Decisions required before build

1. CillyBot vs Profit Centres ownership of approval UX (Nicko + Reil Jake, posted in the Teams chat).
2. GEIDIMCP-48 outcome, or at least a provisional centre set, before owner assignment goes beyond "person".
3. Entity scope for Profit Centres (Geidi IT Services and Geidi Pty Ltd only, or JAB and Zanovar too).
4. Data-handling rules for `outputs/`: committed to the repo, or published only to Plane/SharePoint (Suzyn).
5. Language/runtime confirmation (Python proposed).
