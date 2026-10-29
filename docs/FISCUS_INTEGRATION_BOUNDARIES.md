# Fiscus integration boundaries

**Status:** 2026-10-29. Nicko has said he intends to take over Profit Centres and integrate it with WTW/Fiscus as one system. **That direction does not yet confirm a shared repository, a shared database, a frontend framework or final ownership boundaries.** This document records what is settled, what the prototype assumes for demonstration only, and what needs Nicko's decision. Details of Fiscus itself are in [WTW_FISCUS_INTEGRATION.md](WTW_FISCUS_INTEGRATION.md).

## Settled (verified or already built and tested)

| Boundary | Basis |
|---|---|
| Fiscus owns Wise ingestion, its Business Unit list and the categorisation of each card payment | Fiscus code and PRD; the prototype shows them read-only |
| Fiscus is a transaction-data tool, not a reconciliation system: no matching, no Xero link | Nicko, 2026-10-29; Fiscus code |
| Card payments are evidence of money out, never accounting expense, and never added to accounting totals | Profit Centres rules, tested in Python, SQL and the prototype |
| Profit Centres owns accountable owners, cost-owner decisions, standing rules, allocations, cost→revenue links and the exception queue | HANDOVER; the schema (0001–0010) |
| A cost-owner decision is not payment approval | Schema (separate tables); prototype copy |
| Profit Centres never writes to Fiscus, Wise or Xero | Every adapter; no write path exists |

## Assumed by the prototype for demonstration only

- The two products appear as one workspace, "Profit Centres within a unified WTW/Fiscus finance workspace". The visual integration is a mock-up; no shared shell exists.
- Fiscus data arrives as its CSV export, read through the existing adapter, and is shown read-only.
- Finance can propose Business Unit → cost-centre mappings. Who approves them is open.
- The role names (Finance, cost owner, reviewer, payment approver, administrator) follow Profit Centres' proposed model. Fiscus has its own roles: Admin, Owner, Reviewer, Member.

## For Nicko to decide

1. **Repository:** one repository (Fiscus's), two linked ones, or a monorepo?
2. **Database:** Profit Centres' `profit_centres` schema inside Fiscus's Supabase project, a separate project, or the GEIDIMCP-103 replica? The schema works in all three; RLS and the gateway identity model need checking against Fiscus's own auth set-up.
3. **Identity:** Fiscus uses Microsoft sign-in with roles in its own table. Should one role table serve both, or should each keep its own? How do Fiscus's "Owner" and Profit Centres' "cost owner" relate? They are different things today.
4. **Framework:** fold the screens into Fiscus's Next.js app, or keep them separate and link them?
5. **Data flow:** should Profit Centres read Fiscus through a shared database view (the simplest if one database), the MCP, or the export? Can Fiscus add `balance_id`, the row `id` and `updated_at` (WTW_FISCUS_INTEGRATION N3, N4)?
6. **Ownership of shared concepts:** who owns the Business Unit → cost-centre mapping, and its approval? Fiscus owns the Business Units; GEIDIMCP-48 owns the centres.
7. **Card spend and accounting:** who, if anyone, should match a card payment to the Xero bill it settles? Neither system does today.
8. **Payment approval:** does it belong in the unified system at all, and with what controls?

## What must not change in any integration

- **Security:**
  - verified identity only, never a client-asserted one;
  - RLS on every table;
  - append-only approval history with the hash chain;
  - four-eyes on links;
  - provenance stamped by the database;
  - no service-role key in a browser (`DATABASE.md` §11).
- **Financial rules:**
  - money is never floating-point;
  - currencies are never added together without an approved basis;
  - each accounting line is counted once;
  - card and bank activity is never accounting expense;
  - "Unknown" is never mapped;
  - conflicts are never totalled.
