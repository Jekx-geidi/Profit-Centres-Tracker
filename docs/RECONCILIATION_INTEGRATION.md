# Profit Centres: bank-line imports and source boundaries

**Status:** 2026-10-29 (rev. 4: the "Reconciliation System" is WTW/Fiscus, which is not a reconciliation system), draft for Reil Jake, Nicko, Paul and Finance. The offline side is built and tested on synthetic data. No live connection exists and none is assumed.
Tags: **[V]** verified (source named), **[A]** assumption, **[R]** recommendation.

This document supersedes the parts of the reference pack ([docs/Profit_Centres_AI_Reference_Pack/](Profit_Centres_AI_Reference_Pack/00_READ_FIRST.md)) that assume WTW is ReconcillyBot and that approvals would use Teams cards. The pack itself is kept unchanged. The Fiscus contract is in [WTW_FISCUS_INTEGRATION.md](WTW_FISCUS_INTEGRATION.md).

## 1. The systems, kept separate

**Correction (2026-10-29).** Earlier revisions treated "the Reconciliation System" as an unidentified system. Nicko has since said: *"Im integrating it to WTW, it not really a reconciliation system but a tool that helps angeli get transaction data."* WTW is Fiscus. So there is **no reconciliation system in scope**: nothing in the estate is known to tell Profit Centres which bank or card line pays which Xero document.

| System | What is known | Status |
|---|---|---|
| **WTW / Fiscus** | [V] Nicko's. Renamed from WTW on 27 Oct 2026 (Plane FIS; repo `geidi/dev-team/fiscus` at `5b6edca`). A **transaction-data tool**: Wise card payments (money out only) ingested into Supabase every 15 minutes, a Business Unit set by its Owner role, a table and CSV export for Angeli. No reconciliation, no Xero link | Live. Nicko is integrating with WTW; the read path for Profit Centres is not agreed. See WTW_FISCUS_INTEGRATION.md |
| **ReconcillyBot / CillyBot** | [V] HANDOVER: Nicko's, "reconciliation", adding MCP (22 Oct). [A] Probably the same as WTW/Fiscus | Not confirmed (WTW_FISCUS_INTEGRATION N6) |
| **A reconciliation source** | None identified. Xero's own bank reconciliation (through the GEIDIMCP-103 replica) is the likeliest future one | Not in scope |
| **Xero** | [V] Accounting record. Read via the v0 export now, the GEIDIMCP-103 replica later | v0 export only |

What Fiscus does **not** have [V]: a reconciliation status, any link to a Xero document, refunds, deposits or transfers (all skipped at ingest). So Fiscus alone cannot tell Profit Centres whether a card payment is already in Xero. Fiscus rows therefore go through their own adapter and rules (`sources/fiscus.py`, `card_spend.py`), **not** through the reconciliation interface below: feeding them in as "unreconciled" would make every card payment look like a reconciliation failure.

**The reconciliation interface stays.** `ReconciliationSource`, the CSV adapter and the classification below are kept for a future source that really does state matches (for example Xero bank reconciliation via the replica). They are tested on synthetic data and are not wired to any live system.

## 2. Ownership boundaries

| Concern | Authority | Profit Centres |
|---|---|---|
| Wise ingestion, fee lines | WTW / Fiscus | Reads an export only. Never calls Wise |
| Business Unit per Wise payment, and the Business Unit list | WTW / Fiscus (its Owner and Reviewer roles) | Carries `business_unit_ref` as given. Never sets it, never keeps its own list |
| Categorisation audit | WTW / Fiscus | Points to it; does not copy it |
| Matching bank or card lines to accounting documents | **Nobody identified.** Fiscus does not do it; Xero bank reconciliation may, via the replica | Reads a stated match when a source provides one. **Never matches on its own** |
| Agreements, resale revenue | ConnectWise | Not read yet (Octelium access) |
| Identity, licences | Entra | Not read yet (GEIDIMCP-11) |
| Accounting record | Xero | Reads only |
| Payment approval | Finance (Suzyn), existing process | Nothing. A cost-owner decision never authorises or blocks a payment |
| Accountable owner, monthly approval decisions, standing rules, cost→revenue links, exception queue | **Profit Centres** | Owns these |

**Words.** Fiscus's "Owner" is the person who categorises Wise spend (Paul). Profit Centres' owner is the **accountable owner** of an expense. Fiscus has no transaction approval ("nobody approves transactions", Fiscus glossary); a Profit Centres approval decision is a management sign-off recorded only in Profit Centres, never written to Fiscus.

## 3. The interface (built)

`ReconciliationSource` ([sources/reconciliation.py](../src/profit_centres/sources/reconciliation.py)) is the seam a real adapter will implement:

```python
class ReconciliationSource(Protocol):
    def fetch(self, entity: str | None = None, period: str | None = None) -> FetchResult: ...
```

It returns `ReconciledTransaction` records ([model.py](../src/profit_centres/model.py)) and a list of validation errors. Invalid rows are errors, never dropped. The only implementation is `CsvReconciliationSource`, which reads a local file in the interchange format below. It is tested on synthetic fixtures only.

### Interchange format (proposed, not agreed with any system)

| Column | Required | Notes |
|---|---|---|
| source_system | yes | How the source names itself |
| account_ref | yes | Opaque account ID or label. Never an account number |
| source_id | yes | The source's own stable ID for the line |
| source_version | yes | Integer or ISO 8601 timestamp; higher is newer |
| entity | yes | Legal entity |
| date | yes | ISO date in the entity's local time (Fiscus months are Australia/Sydney) |
| direction | yes | `in` / `out` |
| amount | yes | Never negative; direction gives the sign |
| currency | yes | ISO 4217 |
| transaction_type | yes | `payment`, `fee`, `refund`, `transfer`, `conversion`, `other` |
| status | yes | `unreconciled`, `suggested`, `reconciled`, `excluded`, as the source states it |
| counterparty, description | no | Kept as given |
| parent_source_id | for fees | The payment the fee belongs to |
| business_unit_ref | no | As the source states it |
| matched_system, matched_document_id, match_method, match_confidence | for a match | `matched_document_id` may list several IDs separated by `;` (split payments). `suggested` needs a match; `unreconciled` must not have one |
| evidence | no | |

Profit Centres adds provenance: `source_file`, `source_row` and `raw_sha256` (a hash of the row as read).

## 4. Classification and double counting (built)

[classify.py](../src/profit_centres/classify.py). **No bank line becomes an expense line.** Each current line gets exactly one class:

| Class | When | Counted as expense? | Exception queue? |
|---|---|---|---|
| `payment` | Reconciled, money out, matched to a document | No. **The document is the expense**; the line is payment evidence and links to the ledger line when the document is in it | No |
| `potential_expense` | Reconciled, money out, no document (e.g. card spend never billed) | **No**, until a person confirms it | Yes |
| `transfer` | `transfer` or `conversion` | No. For accounting review | No |
| `credit` | Money in (refund or other) | Never netted against spend automatically | No |
| `uncertain_match` | Status `suggested` | No | Yes |
| `excluded_by_source` | Status `excluded` | No | No (recorded) |
| `exception` | Unreconciled; unknown type; refund recorded as money out; fee whose payment is missing; conflicting versions | No | Yes |

Rules are checked in that order of precedence: excluded, transfer, money in, then type problems, then status.

**Repeated imports are safe.** Records are keyed on `(source_system, account_ref, source_id)`:

- The same row imported twice counts once (`raw_sha256`).
- A newer `source_version` becomes current; the older one is kept as `superseded`.
- Two different rows with the same key and the **newest** version are both marked `conflict`. No winner is picked. Older versions of that key are `superseded` as usual.

Every row, current, superseded and conflicting, is written to `outputs/reconciliation_classification.csv`. Nothing is silently excluded.

**Totals.** `reconciliation_summary.md` totals **current records only**, by class. Conflicting and superseded records are counted in a separate "Not totalled" table and their amounts appear in no total. Summing or averaging the conflicting copies is not an estimate of exposure, so it isn't shown. A fee whose payment is in conflict is an exception of its own.

### Resolving a conflict (Finance)

1. Find it in `exception_queue.csv`: one row per conflicting transaction, with the key (`source_system:account_ref:source_id`), the version and every copy's `source_file:source_row` and the start of its `raw_sha256`.
2. Compare the copies in `reconciliation_classification.csv` (rows with `version_state = conflict`), and in the source files they came from.
3. Ask the source system's owner which record is right. The fix belongs in the source, not in Profit Centres.
4. The source issues a corrected record with a **newer `source_version`**. Re-import it with the earlier files.
5. The corrected record becomes current; both conflicting copies remain in the audit file as `superseded`.

Profit Centres never edits an imported file or picks a version by hand.

**Wise vs Xero.** A Wise card payment for a Xero bill appears twice in the estate. Profit Centres treats them as one only when a source states the match (`reconciled` with the Xero document ID). A `suggested` match stays both visible and uncounted. Profit Centres does not guess matches by amount and date. Fiscus states no matches, so its card spend is kept apart and never counted as expense (WTW_FISCUS_INTEGRATION §6).

## 5. Fiscus read paths

Moved to [WTW_FISCUS_INTEGRATION.md](WTW_FISCUS_INTEGRATION.md) §5. A local CSV export can be read today (`--fiscus`); a live read is not built and `fiscus.load()` raises `SourceBlocked`.

## 6. Open questions

**Nicko** (Fiscus questions are N1–N6 in WTW_FISCUS_INTEGRATION.md §7)
1. ~~What is "the Reconciliation System"?~~ **Answered 2026-10-29:** WTW/Fiscus, which is not a reconciliation system. Still open: whether the RECONCILE Plane project (403 for Reil Jake) is anything else.
2. ~~Read path, `balance_id`/`id`, refunds~~: now N2, N3, N5.
5. Does the Wise feed into Xero carry the Wise reference, so a future source could confirm matches by ID?

**Paul**

6. May Profit Centres use `made_by` and payments from Paul's personal-profile card, given the 12 Oct card-data restriction?
7. Which Business Unit list is authoritative: Fiscus's or GEIDIMCP-48's?

**Finance (Suzyn, Angeli)**

8. Which legal entity owns each Wise balance? How are Paul's personal-profile card payments treated?
9. When a Xero document and a Wise line both exist, is the document always the expense?
10. Is spend the net payment plus its Wise fee?
11. May approval decisions and exception history be kept in this repo?

## 7. Approval decision storage

The decision register (`registers/approvals/<YYYY-MM>.csv`, [decisions.py](../src/profit_centres/decisions.py)) is append-only and validated, and `validate --previous-registers` detects any edit to history. That check compares two copies; it does not stop someone with file access from rewriting both. So:

- **Now:** real decision files are gitignored. Only the empty folder, docs and synthetic fixtures are in Git. Each run's manifest records the SHA-256 of every decision file it read.
- **Production requirement [R], not built:** decisions need storage that is access-controlled (only the decider, and Finance for reading) and tamper-evident (append-only at the storage layer, each record carrying who, when and a hash chained to the previous one, with deletions impossible or logged). Candidates: the `profit_centres` schema in the GEIDIMCP-103 replica, or the approval channel's own audit store once plan 4.3 is decided. **No database is introduced without approval.** Update 2026-10-29: the schema is now written and tested locally ([DATABASE.md](DATABASE.md)): append-only decisions with a hash chain and RLS. It is not deployed; its location awaits approval.
- A decision is cost-owner accountability. Payment approval stays with Finance (Suzyn) and is not recorded here.

## 8. Not done, on purpose

- No connection to Fiscus, Supabase, Xero, Wise or any other live system.
- No endpoint, table, file format or MCP tool assumed for Nicko's WTW integration.
- Suzyn's under-$10 exception and Paul's rule-based auto-approval are not implemented (00_READ_FIRST: updates requiring review).
- No Business Unit → `centre_ref` mapping (waits on question 7 and GEIDIMCP-48).
- No automated approval decisions. An `auto-approved-by-rule` row is entered by a person and checked against the rule; if the rule doesn't cover the line it is raised as an exception and kept.

## 9. Business Units and centres

[V] Fiscus is authoritative for its Business Units and for which Business Unit each Wise payment is in. Nicko named the current list as Administration, Finance, IT, Marketing, Operations, Sales and Unknown (not verified against the live Fiscus table here). [V] GEIDIMCP-48 says no list of cost centres may exist outside Xero, Omega and the model, and has not decided the centre set.

So Profit Centres keeps **no Business Unit list and no centre list**. It keeps only a mapping register, [registers/business_unit_mappings.csv](../registers/business_unit_mappings.csv) ([mappings.py](../src/profit_centres/mappings.py)):

- A row says "in source system S, Business Unit B maps to centre C from date X (to date Y)". Status is `proposed`, `approved` or `rejected`. **Only `approved` rows are applied**, and an approved row needs evidence (the approval reference) and who approved it.
- The production register is **header-only** until Finance approves real mappings. No centre identifiers are invented. Tests use synthetic `CC-TEST-*` references.
- Validation rejects: missing fields, bad or reversed dates, exact duplicates, overlapping approved (or overlapping proposed) mappings for one Business Unit, missing centres, approved rows without evidence or approver, any mapping of "Unknown", and, when a snapshot of the source's own list is supplied (`--source-categories`), names not on it. The snapshot is evidence for checking, not a list Profit Centres maintains.

**Four states are kept apart:**

| State | Meaning | Where it shows |
|---|---|---|
| Uncategorised at the source | The source has no Business Unit for the line yet | Exception (Business Unit mapping) |
| "Unknown" at the source | The source's Owner parked it on purpose. **Never mapped**, even if a mapping row slipped in | Exception (Business Unit mapping) |
| Unmapped | A real Business Unit with no approved mapping in force (none, proposed only, rejected only, or not on the snapshot) | Exception (Business Unit mapping) |
| Unallocated | An accounting expense line with no centre (its owner register row has no `centre_ref`) | "Unallocated" on the review page |

An unassigned accountable owner is separate again: an ownership exception.

**Where mapping is applied.** To reconciliation-import bank lines that are or may be spend (payment, potential expense, uncertain match, exception), and to Fiscus card payments and fees (money out); current versions only, on the line's date (Sydney date for Fiscus). The result is in `reconciliation_classification.csv` (`mapping_status`, `centre_ref`). It is not applied to accounting lines: the v0 export carries no Business Unit, and joining a bank line's Business Unit onto the Xero line it pays would be a new rule nobody has approved. Those lines get a centre only from the owner register.

**Decisions needed (Finance, Nicko, Paul):**

12. Approve, change or reject each mapping, once GEIDIMCP-48 gives the centre set.
13. Should a payment's Business Unit (from Fiscus) set the centre of the Xero expense it pays? Not done until agreed.
14. Who keeps the mapping register, and how often the source-list snapshot is refreshed.

## 10. Monthly review page

`python -m profit_centres review` renders the same in-memory run as `run` into `outputs/reviews/<YYYY-MM>/index.html`. It is static and read-only: no scripts, forms or buttons; nothing loaded from elsewhere; every value HTML-escaped; no timestamps, so the same inputs give the same bytes. Accounting expense and bank lines are shown apart and never added together; currencies are never summed together; conflicts are counted, not totalled; missing data reads "Not available". It lives under the gitignored `outputs/`, so real figures never reach Git.
