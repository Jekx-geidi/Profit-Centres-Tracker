# Profit Centres: WTW / Fiscus integration

**Status:** 2026-10-29, draft for Reil Jake and Nicko. Proposed contract only. **Nothing here has been agreed with Nicko**, and no endpoint, table, file format or MCP tool is assumed to be his plan.

Tags: **[V]** verified in Fiscus's own code or Plane (source named), **[P]** proposed by Profit Centres, **[C]** needs confirmation from Nicko (N), Finance (F) or Paul (P). Fiscus sources were read at `foundry.scale.au/geidi/dev-team/fiscus`, commit `5b6edca`, and Plane project FIS, on 2026-10-29. Read-only; nothing was run.

## 1. What WTW / Fiscus is

Nicko, relayed 2026-10-29: *"Im integrating it to WTW, it not really a reconciliation system but a tool that helps angeli get transaction data."*

- [V] WTW (Wise Transaction Workflow) was renamed **Fiscus** on 27 Oct 2026 (Plane FIS description). Same system.
- [V] It ingests Wise **card payments** (money out) into Supabase every 15 minutes, lets its Owner (Paul) set a Business Unit on each, and gives its Reviewer (Angeli) a dashboard, a transactions table and a CSV export (Fiscus `docs/PRD.md`, `docs/GLOSSARY.md`).
- [V] It is **not a reconciliation system**: no reconciliation status, no matching, no link to any Xero document. Its PRD puts writing to Wise or Xero out of scope.
- So Profit Centres treats Fiscus as a **source of Wise transaction data and Business Unit categorisation**. Fiscus data is evidence of card spend, never accounting expense.
- [V] HANDOVER's "ReconcillyBot / CillyBot" points the same way (Nicko, reconciliation, MCP added 22 Oct), but whether it names Fiscus is **not confirmed** [C-N].

## 2. Who does what

| Area | Nicko (WTW / Fiscus) | Profit Centres | Unconfirmed |
|---|---|---|---|
| Wise ingestion, fee lines | [V] Owns it | Never ingests Wise; reads an export only | — |
| Business Unit list and per-payment categorisation | [V] Owns it (Owner, Reviewer roles) | Never sets or lists Business Units; maps names to centres only once Finance approves | Which list is authoritative vs GEIDIMCP-48 [C-P] |
| The integration itself | [V] "Integrating it to WTW" | Prepares an offline adapter and this proposal | What "it" covers, which side builds what, and the read path [C-N] |
| Read path for Profit Centres | — | Proposes: Reviewer CSV export now (§5) | Export, MCP, or a read-only view [C-N] |
| Expense ownership, monthly approval decisions, standing rules | — | [V] Owns (HANDOVER) | Approval channel (plan 4.3) |
| Allocation, cost → revenue links, exceptions, reporting | — | [V] Owns | — |
| Matching card payments to Xero documents | Not done by Fiscus [V] | Never guesses matches | Who, if anyone, does this [C-N, C-F] |
| Payment approval | — | Not done here | Stays with Finance (Suzyn) |

Other systems: **Xero** holds the accounting documents (the expense); **ConnectWise** holds agreements and resale revenue (blocked on Octelium access); **Entra** holds identity and licences (blocked on GEIDIMCP-11). Profit Centres reads none of them live.

## 3. The export as verified

[V] `web/lib/domain/export.ts` and `web/app/api/export/route.ts`:

- UTF-8 **with BOM**, **CRLF** line endings, RFC 4180 quoting.
- A field starting with `=`, `+`, `-`, `@`, tab or CR gets a leading `'` (spreadsheet guard). The adapter removes exactly that.
- Rows come from `v_transactions` ordered by date, descending, capped at **20,000** (a larger export is refused, not truncated). Filterable by month (Sydney), Business Unit, currency.
- One row per payment **and** one per fee.
- Requires a signed-in Reviewer, Owner or Admin.

Columns, in order: `date, type, wise_reference, parent_reference, balance, direction, net_amount, currency, payee, made_by, description, business_unit, status, note, categorised_by, categorised_at`.

## 4. Proposed import contract

| Concern | What is verified | What Profit Centres proposes | To confirm |
|---|---|---|---|
| **Identity** | [V] Fiscus keys a row by `(balance_id, wise_reference)` (`001_schema.sql`); its row `id` is a stable UUID. The export carries the balance **label**, not `balance_id` or `id` | Key = `("fiscus", balance label, wise_reference)`. `wise_reference` is **not** assumed unique across balances | [C-N] Add `balance_id` and Fiscus `id` to the export; labels can change on re-ingest (`store.ts` upserts them) |
| **Date and time zone** | [V] `date` = UTC ISO timestamp. Fiscus buckets months in Australia/Sydney (`002_web_views.sql`) | Convert to the Sydney calendar date (AEST/AEDT handled by `tzdata`) so months match Fiscus | — |
| **Amount** | [V] `net_amount numeric(18,2)`, never negative, exported with two decimals. [V] Ingest computes net = total − fee in JavaScript numbers before storing (`ingest/src/map.ts`) | Parse as `Decimal`; reject anything that isn't `digits.dd` | [C-N] Whether float rounding at ingest can differ from Wise's statement by a cent |
| **Currency** | [V] Three-letter code | Never sum across currencies | — |
| **Fees** | [V] A fee is its own row: `type = fee`, `wise_reference = FEE-<payment ref>`, `parent_reference` = the payment. A fee always takes its payment's Business Unit (PRD decision 10) | Card spend = payment net + its fee, each counted once. A fee whose payment is missing or in conflict, or whose Business Unit differs, is an exception | [C-F] Is spend net + fee? |
| **Business Unit** | [V] `business_unit` name; `status` is `categorised`, `uncategorised` (none yet) or `unknown` (parked on purpose) | Kept exactly. Uncategorised, Unknown and unmapped stay separate. "Unknown" never maps to a centre | [C-P] Authoritative list |
| **Categorisation history** | [V] Export has the latest `categorised_by` / `categorised_at` only. Full history is in `categorisation_audit`, via the MCP's `transaction-history` | Keep the two export fields as evidence; do not copy Fiscus's audit | — |
| **Version** | [V] No version or `updated_at` in the export (the table has `updated_at`) | Without a version, the same key with different content across exports is a **conflict**: both copies kept, neither totalled or chosen | [C-N] Add `updated_at` to the export, so a later export can supersede an earlier one |
| **Provenance** | — | Add file name, row number, and SHA-256 of the row as read | — |
| **Legal entity** | [V] Not in the export. The label is built from the Wise profile name (`balanceLabel` in `map.ts`) | **Never inferred from the label.** Entity comes only from `registers/fiscus_balance_entities.csv` (header-only until Finance fills it); otherwise an exception | [C-F] Entity per Wise balance |
| **Refunds and credits** | [V] Ingest takes card payments out only; deposits, refunds and transfers are skipped (`isCardPayment`). The schema allows `direction = in` | A money-in row is kept as a credit, shown separately, never netted, and raised for review | [C-N] Will refunds be ingested? If not, where do they come from? |
| **Duplicates** | — | Same key and same bytes: counted once. Same key, different bytes: conflict (above) | — |
| **Cardholder** | [V] `made_by` = cardholder's full name (`012_made_by.sql`). Ingest includes Paul's personal-profile card (PRD decision 18) | **Not kept**: only whether a name was present. Never written to outputs or the review page. Personal-profile balances get no entity until Finance says so | [C-P] May Profit Centres use `made_by`, or Paul's personal-card payments, at all? |

## 5. Read path (not built)

| Option | Status |
|---|---|
| **A. Reviewer downloads the CSV export; Profit Centres reads the file** | The adapter supports this today, on synthetic data. Needs a Profit Centres reader to be given a role by the Fiscus Admin [C-N] |
| B. Fiscus MCP read tools | Not built. 200-row cap with no paging, amounts as JSON numbers, interactive sign-in, not yet in Janus; the Reviewer role also carries Business Unit write tools |
| C. A read-only view or role for Profit Centres | Not built. Needs a Fiscus migration (Nicko) and Wayne's review |

`sources/fiscus.py`: `load_export(path)` reads a local file; `load()` (a live read) raises `SourceBlocked`.

## 6. The adapter

[sources/fiscus.py](../src/profit_centres/sources/fiscus.py) parses and validates. [card_spend.py](../src/profit_centres/card_spend.py) applies the rules. Use: `python -m profit_centres run|review ... --fiscus export.csv` (repeatable). Outputs: `fiscus_card_spend.csv` and a "Wise card spend (WTW/Fiscus)" section on the review page.

**Rejected, with a reason, never dropped:** missing columns or required fields; timestamps without a UTC offset; amounts that are negative, not two decimals, in exponent form or with separators; a bad currency, type or direction; a fee without a parent, or whose reference isn't `FEE-<parent>`; a payment with a parent; a `status` that contradicts `business_unit`. Any rejected row stops the run before anything is written.

**Never counted as expense.** Card spend is not added to accounting expense, to reconciliation-import bank lines, or across currencies. Conflicts appear in no total.

**Limits.**
- Identity depends on the balance label until the export has `balance_id` (N3).
- Without a version, re-categorising a payment between two exports creates a conflict. Use one export per period until `updated_at` is exported (N4).
- No matching to Xero: a card payment may also be a Xero bill or bank-feed line. Profit Centres never adds it to expense, so nothing is double counted, but it also can't say which card payments are already in Xero.

## 7. Questions

**Nicko**
- **N1.** What does "integrating it to WTW" cover, and which parts are you building? Should Profit Centres read from Fiscus, or should Fiscus read from Profit Centres?
- **N2.** Which read path suits you (§5)? Can a Profit Centres reader have a read-only role?
- **N3.** Can the export include `balance_id` and Fiscus's row `id`?
- **N4.** Can the export include `updated_at`?
- **N5.** Will refunds and credits be ingested?
- **N6.** Is "ReconcillyBot / CillyBot" in HANDOVER the same as Fiscus?

**Finance (Suzyn, Angeli)**
- **F1.** Is card spend the net payment plus its Wise fee?
- **F2.** Which legal entity owns each Wise balance (fills `registers/fiscus_balance_entities.csv`)?
- **F3.** Approve Business Unit → centre mappings once GEIDIMCP-48 sets the centres.

**Paul**
- **P1.** May Profit Centres use `made_by`, and payments from your personal-profile card?
- **P2.** Fiscus's Business Unit list or GEIDIMCP-48's: which is authoritative?
