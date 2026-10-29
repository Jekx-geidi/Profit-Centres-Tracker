# Profit Centres: integration matrix

**Date:** 2026-10-26. Tags: **[V]** verified, **[A]** assumption, **[R]** recommendation. No credentials, tokens or secrets are recorded here. Do not add any.

## Summary

| System | Purpose for Profit Centres | Readiness | Main blocker |
|---|---|---|---|
| Xero | Expense lines, suppliers, accounts, tracking categories, sales invoices | **Amber**: reads work, history is unreliable | No date filter, token expiry on long runs. GEIDIMCP-103 unassigned |
| ConnectWise | Customer agreements, additions (resold licences), time entries | **Amber**: mirror exists | Octelium access (401 as of 2026-09-27, current status unknown). No shared client key (GEIDIMCP-94) |
| Microsoft Entra | Licence SKUs, seats bought vs assigned, user ↔ owner identity | **Red** | GEIDIMCP-11 Blocked. Licence reads not in scope or approved |
| Geidi-MCP Gateway | Single governed access path, identity, allowlists, call logs | **Green** for reads | Identity seam (GEIDIMCP-31). Per-tool allowlists need extending for new roles |
| Omega | Authoritative definition of "cost centre" and the centre set | **Amber** | Needs the GEIDIMCP-48 decision first |
| ReconcillyBot / CillyBot | Possible host for monthly approval UX | **Unknown** | Repo not located. Split not agreed |

---

## 1. Xero

| Aspect | Detail |
|---|---|
| Purpose | Source of record for spend (bills, spend-money, repeating bills), suppliers, chart of accounts, tracking categories, and for revenue (sales invoices) |
| Existing implementation | [V] Gateway-registered servers: `xero-mcp-geidi-it-services`, `xero-mcp-geidi-pty-ltd`, `xero-mcp` (JAB), Zanovar. Third-party `xero-mcp-server` plus custom tools in `docker/xero-mcp/gateway.mjs` (source not inspected) |
| Required data | Bills + line items (supplier, account code, amount, currency, date, tracking), repeating bills, contacts (supplier flag), accounts, tracking categories, sales invoices + line items (for R4), credit notes. Bank transactions only through an authorised finance user, with staff pay removed |
| Available tools | [V] `list-invoices`, `list-contacts`, `list-accounts`, `list-tracking-categories`, `list-repeating-invoices`, `list-organisation-details`, `list-profit-and-loss` (broken for periods), `list-bank-transactions` (Suzyn only) |
| Authentication | [V] Per-user OAuth through janus Connected Accounts. Finance zone `xero-finance-readonly`. Scopes `accounting.transactions.read` and `accounting.banktransactions.read` (read-only) |
| Missing functionality | [V] Invoice date-range filter. P&L by period. Supplier/customer contact filter. Token auto-refresh for runs over 30 minutes. [R] Bulk/incremental history should come from the GEIDIMCP-103 replica, not MCP paging |
| Security considerations | [V] Bank transactions expose staff pay. Gateway enforces a caller allowlist (Suzyn) since 2026-10-14. [V] Paul's cards are restricted to Paul, Gina and Suzyn. No card or pay data in Plane or repos. [R] Profit Centres outputs carry supplier names and amounts only |
| Dependencies / blockers | GEIDIMCP-103 (unassigned). ChrisJane on gateway defects. Suzyn for bank/card spend. Entity-scope ruling (JAB/Zanovar) |
| **Write access** | **None required. None to be requested.** No transactions, bank rules, tracking categories or chart-of-accounts changes |

## 2. ConnectWise

| Aspect | Detail |
|---|---|
| Purpose | Revenue side of R4: which customer a resold item (e.g. a Microsoft licence) is billed to, at what price, from when. Labour cost/consumption (time entries) for service-line margin |
| Existing implementation | [V] ConnectWise Postgres mirror read through Octelium `cw-data-readers`. ConnectWise MCP (module "ConnectWise capability"). BrightGauge views ported by Joshua |
| Required data | Companies, agreements, agreement additions (product, quantity, unit price, unit cost, effective dates), procurement/purchase orders (links distributor purchase to customer), invoices, time entries |
| Available APIs / tools | [V] SQL views on the mirror (schema `cw`). [V] ConnectWise MCP. [A] Agreement additions and procurement tables are replicated. Wave 3 (time entries) is a stated dependency of GEIDIMCP-96, so not every table is confirmed present |
| Authentication | [V] Octelium identity-aware access (`cw-data-readers` group). [A] Reil Jake's membership not confirmed |
| Missing functionality | Shared client key between ConnectWise company, IT Portal `CrmClient` and Xero contact (GEIDIMCP-94). A view linking procurement line → agreement addition → customer invoice |
| Security considerations | Customer pricing and margin are commercially sensitive. [R] Margin outputs go to a restricted audience until Paul rules on transparency for margin specifically (his 2026-09-23 transparency principle covered costs) |
| Dependencies / blockers | Octelium 401 (reported 2026-09-18, re-check). GEIDIMCP-94 (Junrey decides). GEIDIMCP-53 view layer |

## 3. Microsoft Entra ID (and Microsoft 365 licensing)

| Aspect | Detail |
|---|---|
| Purpose | (a) Seats bought vs assigned per SKU for internal licences (GEIDIMCP-47). (b) Resolve a named owner to a real, active identity. (c) Team/group membership for owner and centre mapping |
| Existing implementation | [V] None. GEIDIMCP-11 (Entra apps/SSO export) is Blocked |
| Required data | `subscribedSkus` (prepaid vs consumed units), users with `assignedLicenses`, sign-in activity (last used), groups. For CSP resale, the customer-tenant licence counts come from the CSP/distributor portal or ConnectWise, **not** Geidi's Entra |
| Available APIs | Microsoft Graph, read-only application permissions (`Organization.Read.All`, `User.Read.All`, `AuditLog.Read.All` for sign-ins, `Group.Read.All`). [A] No Entra MCP is registered on the gateway (none seen in the evidence) |
| Authentication | [R] App registration with read-only application permissions, approved by Ivan (cybersecurity) and Evgeny (Entra admin) per GEIDIMCP-11. Secret held in an approved vault, never in the repo |
| Missing functionality | Approval. App registration. Licence scope added to GEIDIMCP-11 |
| Security considerations | Directory data is personal data. Export only the fields needed. Sign-in logs are sensitive. No tokens in files |
| Dependencies / blockers | GEIDIMCP-11 blocker (reason not recorded on the ticket, needs updating). Ivan/Evgeny approval |

## 4. Geidi-MCP Gateway (`janus.scale.au`)

| Aspect | Detail |
|---|---|
| Purpose | The only access path for agent reads of Xero (and later the replica's financial MCP). Provides identity, allowlists and call logging |
| Existing implementation | [V] Deployed. Keycloak groups, Connected Accounts OAuth, zone allowlists, `candidates.yaml` approved-capability list |
| Required for Profit Centres | A finance-zone role for whoever runs the Profit Centres scripts. [R] If a financial MCP over the replica is built (GEIDIMCP-103), register it here. Do not stand up a separate Profit Centres MCP server |
| Authentication | [V] Per-user. Tool-level caller allowlists |
| Missing functionality | Long-run token refresh. [A] Exportable call log for the audit trail (not verified) |
| Security considerations | Every new tool or scope needs governance sign-off (`candidates.yaml` plus a Wayne review, per the 2026-10-05/12 precedent) |
| Dependencies / blockers | ChrisJane (gateway owner). Identity seam GEIDIMCP-31 |

## 5. Omega

| Aspect | Detail |
|---|---|
| Purpose | Single authoritative definition of "cost centre", "profit centre", "centre owner", "allocation driver" and the approved centre list |
| Existing implementation | [V] `geidi` tenant exists, with a term-registration procedure (GEIDIMCP-33) |
| Required data | Term definitions from the brief's "Definitions to use" section, once GEIDIMCP-48 adopts them |
| Available APIs / tools | [A] Omega exposes terms via Trinity/Registry `/knowledge` and the `geidi-knowledge` MCP (per the TSS project description). Not verified for write |
| Authentication | Registry OAuth (separate from gateway Keycloak; seam GEIDIMCP-31) |
| Missing functionality | The decision (GEIDIMCP-48). Wayne's registration |
| Security considerations | Low. Vocabulary only |
| Dependencies / blockers | GEIDIMCP-48 ADR. Wayne |

## 6. ReconcillyBot ("CillyBot")

| Aspect | Detail |
|---|---|
| Purpose | Candidate host for the monthly approval UX (adaptive cards) and owner of financial reconciliation |
| Existing implementation | [A] Most likely the WTW project: n8n workflow, Supabase (`business_units`, `claim_wise_review_batch`, RLS + least-privilege role done), Teams adaptive cards via Power Automate, Google Sheet output. Not confirmed. RECONCILE project is 403 |
| Required data | Approval items (expense, owner, amount, period), owner identity (Entra/Teams), decisions back |
| Available APIs / tools | [V] Callback webhook with a shared-secret header (WTW-77 "X-Wise-Review-Secret", WTW-88). [V] Nicko plans to add MCP to it (HANDOVER, Teams 22 Oct 2026) |
| Authentication | [V] Shared-secret webhook. Supabase role with RLS |
| Missing functionality | Monthly cadence. Approval (not categorisation) semantics. Standing rules. Multi-approver routing |
| Security considerations | Shared-secret webhooks need rotation and transport security. Approval decisions are audit-relevant and must be immutable |
| Dependencies / blockers | Repo location. Nicko's agreement on the split. "Too many cards" usability concern (Nicko) |

---

## 7. ReconcillyBot ↔ Profit Centres responsibility matrix

**Nothing in this table is approved.** "Confirmed" means a source states it. "Proposed" is this audit's suggestion for Reil Jake and Nicko to agree and post in the Teams "Profit-Centres" chat (HANDOVER "Open").

| Responsibility | Confirmed today | Proposed owner | Rationale |
|---|---|---|---|
| Financial (bank/card) reconciliation | [V] HANDOVER: "CillyBot: reconciliation". [V] WTW categorises Wise transactions | **ReconcillyBot** | Already built there. Profit Centres consumes its categorised output and does not re-reconcile |
| Expense ownership (named individual per recurring expense) | [V] HANDOVER: Profit Centres owns "owners" | **Profit Centres** | No other system holds it |
| Monthly approvals: *record and rules engine* | Not confirmed anywhere | **Profit Centres** | Approval rules depend on owners, the ledger and history, which Profit Centres holds |
| Monthly approvals: *user interface* (Teams cards) | [V] HANDOVER poses it as a question: "possibly the monthly approval UX?" | **ReconcillyBot** (if Nicko agrees) | Card delivery, callbacks and Teams plumbing exist. Condition: one digest per owner per month, given Nicko's "too many cards" concern |
| Recurring approval rules ("approve for 6 months") | Not confirmed | **Profit Centres** | Rules are business data tied to owners, not UI |
| Cost-centre classification: *definition and list* | [V] GEIDIMCP-48: Xero tracking categories + Omega term + model | **Omega / Xero via GEIDIMCP-48 (Nicko)** | Neither bot should own a list. WTW `business_units` should read from the same source |
| Cost-centre classification: *tagging individual transactions* | [A] WTW tags Wise transactions by business unit | **ReconcillyBot** for bank/card lines. **Profit Centres** for recurring-expense lines | Split by input stream. Both use the one GEIDIMCP-48 list |
| Allocation / shared-cost rules | [V] HANDOVER: Profit Centres | **Profit Centres** | Per the brief §4 |
| Cost → revenue mapping | [V] HANDOVER: Profit Centres | **Profit Centres** | Needs ConnectWise and Xero sales joins that ReconcillyBot does not touch |
| Reporting | Not confirmed | **Profit Centres** (monthly centre/owner/margin view). **ReconcillyBot** (reconciliation status) | Each reports on what it owns |
| Audit history | Not confirmed | **Both, each for its own decisions.** Profit Centres for owner/rule/approval/link decisions. ReconcillyBot for categorisation decisions | Avoid one system logging the other's decisions second-hand |
| MCP exposure | [V] Nicko plans MCP for CillyBot (Teams, 22 Oct) | Each exposes read-only views **through the gateway**. No duplicate Xero tools | Gateway decision 1 |
