# Phase 1.6A: unified Finance application prototype

**Status:** 2026-10-29. A frontend-only **demonstration** on synthetic data. Not a production application, not deployed, connected to nothing. Implemented features and proposed production capabilities are kept apart below.

## What it is

A browser prototype that shows how Profit Centres' Finance and cost-owner work could look **inside a unified WTW/Fiscus finance workspace**, which Nicko has said he intends to build. It reuses the project's terms and the Python engine's results, and it keeps the database's security boundaries visible.

It does not decide anything that hasn't been decided: shared repository, shared database, framework and ownership boundaries all remain open ([FISCUS_INTEGRATION_BOUNDARIES.md](FISCUS_INTEGRATION_BOUNDARIES.md)).

## Running the demo

```sh
# from the repository root; serves on this machine only
python -m http.server 8765 --bind 127.0.0.1 --directory prototype
# then open http://127.0.0.1:8765/
```

Browsers block ES modules from `file://`, so open it through the local server, not by double-clicking.

**Demo deep links** use the same validated role switcher, for walking someone through it:

| Link | Shows |
|---|---|
| `#/dashboard?role=finance` | Finance overview |
| `#/register?role=finance` | Expense register, with Fiscus card activity |
| `#/review?role=cost_owner&owner=sam.chen@example.test` | A cost owner's review workspace |
| `#/exceptions?role=finance&tab=ownership` | Exceptions: missing ownership |
| `#/mappings?role=finance` | Business Units and cost-centre mapping |
| `#/report?role=reviewer&period=2026-09` | Finance review, as a reviewer, for September |

## Screens (implemented)

| Screen | What works |
|---|---|
| **Overview** | Expense totals per currency (never added together); ownership and cost-centre coverage; pending reviews; open exceptions; card and bank activity (Finance only); recent runs, including the failed and repeated imports; completeness warnings; a period selector (Aug–Oct 2026) |
| **Expense register** | Search; filters (entity, owner, approval status); sortable columns with `aria-sort`; pagination; source reference and period; entity; cost centre or "Unallocated"; owner; approval status; an evidence dialog; exception markers. Fiscus card activity sits in its own panel, labelled as **not** accounting expense |
| **Cost-owner review** | The owner's own lines, with amount, entity, centre, source and standing-rule note (e.g. "R-102 revoked 2026-10-01"), open exceptions and earlier decisions. Approve, Reject (note required) and Request clarification (note required), confirmed in a dialog. "Your previous decisions" history. Read-only for every other role |
| **Exceptions** | Tabs for unknown classifications, missing ownership, duplicate source records, conflicting source versions, unmatched financial evidence, missing cost-centre mappings, legal entity not confirmed, and incomplete revenue evidence. Finance can assign, mark in review and resolve (once, with a note); each has a history |
| **Business Units** | Fiscus's Business Unit list (read-only, "Unknown" never mapped); the proposed mapping register with effective dates and status; coverage of card rows; unmapped and conflicting rows; a Finance-only "propose a mapping" form that never changes Fiscus |
| **Finance review** | Totals per currency; approval progress; outstanding exceptions by view; completeness; a table showing how "Not available", "Unknown" and "0.00" differ; processing history with input hashes; the demonstration log; the open permission questions |

Loading, error ("could not load its data") and empty states are implemented. Every action is labelled as a demonstration.

## Simulated workflows (implemented, in-tab only)

- **Cost decisions:** only the accountable owner, only on their own lines; a rejection or a query needs a note; a changed mind is a new row; the earlier state is never mutated.
- **Exceptions:** Finance only; open → in review → resolved; resolved is final.
- **Mapping proposals:** Finance only; must be a Fiscus Business Unit; never "Unknown"; added as `proposed`, never applied, and Fiscus's list is untouched.
- All of it lives in the tab's memory. A reload discards it. Nothing is written to PostgreSQL, Fiscus or anywhere else.

## Where the numbers come from

`prototype/tools/build_data.py` writes a synthetic source set (`prototype/data/source/`) and runs it through **the existing Python pipeline** for each month. Ownership, rule coverage and notes, exceptions, card spend, mapping states and bank classes all come from the tested engine; the browser only counts and shows them.

`tests/test_prototype.py` fails if the committed `synthetic.json` differs from a fresh run. The JavaScript totals are checked against values the Python engine computed with `Decimal`.

## Tests

| Suite | Count | Covers |
|---|---|---|
| `prototype/tests/*.test.js` (Node's built-in runner, no dependencies) | 30 | money in exact cents; currency separation against Python's totals; duplicate imports counted once; failed runs excluded; card activity never expense; approval status and visibility; unavailable vs unknown vs zero; completeness; decision, exception and mapping transitions and refusals; role visibility on every screen; filters, sorting and paging; every exception view; missing data; evidence visibility; HTML escaping; responsive navigation markup; accessibility attributes; the page cannot reach any service |
| `tests/test_prototype.py` (pytest) | 5 | data equals the engine's output; sources match the generator; data is synthetic only (no real names, `example.test` addresses, `CC-DEMO-` centres, no cardholder); engine results reach the prototype; runs the Node suite when Node is present |

Visual QA: headless Edge at 1366px (every screen) and at a true 390px phone width (register and review). It caught and fixed two real issues: the header labels had insufficient contrast, and first load scrolled past the demonstration banner.

## Not implemented (proposed for production)

- Real sign-in, real authorisation, real persistence of decisions, exceptions and mappings.
- Any backend: `BackendAdapter` is a documented interface whose only instance refuses every call.
- Payment approval: Finance's process, not represented.
- Allocation editing, revenue linking and role administration screens.
- Internationalisation, and automated cross-browser and screen-reader testing.

## Known limitations

- Three months of synthetic data; no performance testing at real volumes.
- Role switching is open to anyone on the page, by design: it is a demonstration, not security.
- No automated accessibility engine (such as axe) was run. Checks are structural tests plus manual visual review.
- The prototype reads one JSON snapshot; it cannot show the live state of anything.
