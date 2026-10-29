# Profit Centres: gap analysis

**Date:** 2026-10-26. Tags: **[V]** verified, **[A]** assumption, **[R]** recommendation. Evidence is in [TECHNICAL_AUDIT.md](TECHNICAL_AUDIT.md).

This document compares Paul's five requirements (from [HANDOVER.md](../../HANDOVER.md)) with what exists today.

## 1. Requirement-by-requirement gap

| # | Paul's requirement | What exists | Gap | Size |
|---|---|---|---|---|
| R1 | Every expense allocated to a **named responsible individual** | [V] Supplier table v0 (GEIDIMCP-46) with no owner column. [V] GEIDIMCP-47 plans system/team owner, Backlog | No owner field anywhere. No owner register. No rule for how an owner is assigned or evidenced (the brief forbids inferring authority from job title) | **Large** |
| R2 | **Monthly approval** by that individual | [V] WTW adaptive-card flow for daily Wise *transaction categorisation* | No monthly *expense approval* flow. No approval record. Unclear whether WTW/CillyBot should host it (open with Nicko) | **Large** |
| R2a | **Recurring approval rules** ("keep approving this for 6 months") | Nothing | Needs a rule model (scope, amount tolerance, expiry, revocation), its storage and its audit trail | **Medium** |
| R3 | Linked to an **operational system, team or cost centre** | [V] GEIDIMCP-47 (system/team join) and GEIDIMCP-48 (cost-centre decision), both Backlog and overdue. [V] WTW `business_units` | The cost-centre set is undecided. Two lists are emerging (WTW `business_units` vs the GEIDIMCP-48 Omega term) | **Medium (mostly decision, not code)** |
| R4 | Linked to **actual customer revenue** where applicable (e.g. the $4 → $5 Microsoft licence) | [V] ConnectWise mirror, IT Portal `CrmSubscription`, Xero sales invoices exist as sources. [V] GEIDIMCP-96 seam proposed | No join between a distributor/CSP purchase line and the customer agreement/invoice line that resells it. No shared client key (GEIDIMCP-94 open) | **Large** |
| R5 | **Verifiable source records**, not estimates | [V] v0 keeps Xero as source, records the tools used, excludes withholding tax, labels gaps | No stable source-ID scheme across systems yet. Geidi Pty 12-month coverage incomplete. Bank/card spend invisible to non-Suzyn callers | **Medium** |

## 2. Capability gaps

| Capability | Status in estate | Gap to close | Owner today |
|---|---|---|---|
| Complete 12-month spend history | Partial | Reliable backfill. [R] Depends on GEIDIMCP-103 (replica spike), not on more MCP paging | GEIDIMCP-103 unassigned |
| Bank / card / direct-debit spend | Restricted | Only Suzyn may call `list-bank-transactions`. Card data is restricted to Paul, Gina and Suzyn and kept out of Plane/repos | Suzyn / ChrisJane |
| Internal vs pass-through split | Pending | Marge/Suzyn validation of the v0 candidates | Gina |
| Supplier → system → owner | Not started | GEIDIMCP-47 | Christine |
| Entra licence seats vs users | Not started | GEIDIMCP-11 is blocked. Its scope (apps/SSO) omits licence SKUs. [R] Add `subscribedSkus` and per-user licence assignment reads | Reil Jake |
| Cost-centre set | Undecided | GEIDIMCP-48 ADR | Nicko |
| Owner register + evidence | Missing | New. Belongs to Profit Centres | Reil Jake (proposed) |
| Monthly approval + rules | Missing | New. Host TBD (CillyBot vs Profit Centres) | Reil Jake + Nicko to agree |
| Purchase → resale revenue link | Missing | New join across Xero bills (Pax8/Dicker/Ingram/Microsoft CSP), ConnectWise agreements/additions, Xero sales invoices | Not assigned |
| Exception queue | Missing | The brief requires unresolved items to stay visible rather than be forced to 100% | Not assigned |
| Decision audit trail | Missing | Who approved, assigned or overrode what, when, and on what evidence | Not assigned |
| Margin reporting | Missing | Comes after R4. Xero P&L tool cannot do periods | Not assigned |

## 3. Process and governance gaps

1. **[V] No Plane module "Profit Centres" exists** in GEIDIMCP. `HANDOVER.md` assigns its creation to Reil Jake. Not done in this audit, because the task's restrictions forbid creating Plane items.
2. **[V] The CillyBot / Profit Centres split is not agreed** (HANDOVER "Open").
3. **[V] Where GEIDIMCP-46/47/48 live is undecided:** moved into the new module, or kept and linked.
4. **[V] The tracer-bullet tickets are all overdue** (targets 10–16 Oct). Profit Centres phases 1–3 depend on them.
5. **[V] Two competing category lists.** WTW S-03 "Decide the real Business Unit list" and GEIDIMCP-48 "no other list of cost centres outside Xero/Omega/the model" contradict each other unless reconciled. Reil Jake is assigned WTW-80 (seed `business_units`), so he is well placed to raise it.
6. **[A] No named finance lead has signed off accounting treatment.** The brief asks who that is. Suzyn is assumed but not confirmed.
7. **[V] Entity scope conflict.** The brief says "across the group's businesses". The 2026-10-08 G-12 ruling keeps JAB and Zanovar *out* of the cost review. Profit Centres needs its own ruling.

## 4. What is *not* a gap (do not rebuild)

- MCP gateway, Keycloak, per-user Xero OAuth, finance-zone allowlists. [V]
- Xero MCP read tools, including `list-repeating-invoices`. [V]
- ConnectWise mirror and ConnectWise MCP read path. [V] (Octelium access needs re-checking.)
- Recurring vs one-off classification rules and withholding-tax handling in v0. [V]
- Teams adaptive-card delivery and response handling in WTW. [V]
- Omega as the vocabulary authority. Registry as the workload/OAuth authority. [V]
