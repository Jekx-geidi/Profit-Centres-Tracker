# Profit Centres: data contract

**Status:** v0.1, matches `src/profit_centres/model.py`. Offered as input to GEIDIMCP-103 (plan 1.6). When the registers move into the replica's `profit_centres` schema, keep these columns.

## Stable line ID

```
line_id = "el_" + sha256(source_system ␟ entity ␟ source_id ␟ line_index)[:16]
```

`␟` is U+001F. The ID depends only on where the line came from, never on row order or run date. Two rows with the same four values are an error.

## ExpenseLine (`outputs/expense_ledger.csv`)

| Column | Type | Notes |
|---|---|---|
| line_id | text | See above |
| source_system | text | `xero` for the v0 export |
| source_id | text | Xero invoice/bill ID |
| line_index | int | Line number within the source document |
| entity | text | Legal entity. Mandatory. Not replaced by a centre |
| date | ISO date | |
| supplier | text | As recorded in the source |
| account_code | text | Original coding, unchanged |
| description | text | |
| amount | decimal | Source currency. Never FX-converted |
| currency | ISO 4217 | |
| withholding_tax | decimal | Account 2-101 lines on the same bill, held here so they never count as spend |
| tracking | text | Original Xero tracking, unchanged |
| recurring_class | text | From v0 |
| internal_or_passthrough | text | From v0. Blank until Suzyn/Marge validate |

## Registers (`registers/`, human-maintained, PR-reviewed)

### owners.csv

| Column | Required | Notes |
|---|---|---|
| subject | yes | Supplier name, matched case-insensitively |
| entity | no | Blank = all entities. An entity-specific row beats a blank one |
| owner_upn | yes | Entra UPN. Format-checked now; checked against Entra once GEIDIMCP-11 is unblocked |
| centre_ref | no | Pointer to the Omega term / Xero tracking option (GEIDIMCP-48). Never a local list |
| evidence | yes | Why this person. Not a job title alone |
| confidence | yes | high / medium / low. Low raises an exception |
| effective_from | yes | ISO date |
| effective_to | no | ISO date. Blank = open-ended. Periods for one subject may not overlap |
| assigned_by | yes | Who made the assignment |

### approval_rules.csv

| Column | Required | Notes |
|---|---|---|
| rule_id | yes | Unique |
| owner_upn | yes | Rule applies only to lines this person owns |
| subject | yes | Supplier name, or `*` for any supplier the owner owns |
| entity | no | Blank = all entities |
| max_amount | yes | Positive. Per line, in `currency` |
| currency | yes | Must match the line's currency |
| tolerance_pct | yes | Ceiling = max_amount × (1 + tolerance_pct / 100) |
| valid_from, valid_to | yes | "Approve for 6 months" = a 6-month window |
| created_by | yes | |
| revoked_at | no | Lines dated on or after this are not covered |

Credits and zero amounts are never auto-approved. Rows are not deleted: revoke with `revoked_at`.

### revenue_links.csv

| Column | Required | Notes |
|---|---|---|
| cost_line_id | yes | Must exist in the ledger |
| revenue_source | yes | e.g. `xero`, `cw` |
| revenue_source_id | for hard links | Invoice line or agreement addition ID |
| customer_key | no | Pending GEIDIMCP-94 |
| method | yes | `direct_id`, `procurement_link` (can be hard), `agreement_addition`, `manual` (always candidates) |
| confidence | yes | high / medium / low |
| evidence | for hard links | |

## Exception queue (`outputs/exception_queue.csv`)

`subject, reason, information_needed, raised_at, owner, line_count, line_ids`. One row per supplier/entity/reason, not per line.
