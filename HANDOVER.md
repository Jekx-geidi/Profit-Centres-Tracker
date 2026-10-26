# Profit Centres: handover (2026-10-26)

**Owner:** Reil Jake Engaña (RJ). **Questions:** Paul or Suzyn Shih.
**Discussion:** Teams group chat "Profit-Centres" (Paul, RJ, Nicko, Suzyn).
**Brief:** `cost-center-and-transaction-allocation-brief.md`. It is read-only discovery first: no chart-of-accounts, tracking-category, bank-rule or transaction changes until management and the finance lead approve.

## What Paul wants (his words, condensed)

- Every expense is allocated to a named individual, who approves it monthly.
- Approvers can set rules (e.g. "keep approving this for 6 months") so nobody repeats busywork. Innovation is encouraged.
- Costs are tied to profit with a hard link to something real. Example: a Microsoft licence costs $4 and we sell it for $5. Who bought it, when, and where's the record? Everything is (or should be) wired up, so the link should exist rather than be estimated.

## Decision: a module in GeidiMCP, not a new Plane project

Claude made this call on Paul's delegation. The work goes in a **"Profit Centres" module inside the Plane project GEIDIMCP (Geidi-MCP)**. Reason: GeidiMCP already holds the tracer bullet:

- GEIDIMCP-46: recurring-expense table (Xero via the MCP gateway)
- GEIDIMCP-47: joined to the systems inventory and Entra seats
- GEIDIMCP-48: evidence-based cost-centre decision (Nicko's; Xero tracking categories + Omega terms)

Source: `msp/geidi-mcp/program/INITIATION-REPORT.md`, decision 7.

## Open: reconcile with CillyBot / ReconcillyBot (RJ + Nicko)

Nicko is finishing ReconcillyBot ("CillyBot") and plans to add MCP to it (Teams, 22 Oct 2026). RJ and Nicko need to agree the split and post it in the Teams chat:

- CillyBot: reconciliation, and possibly the monthly approval UX? (It already has an approval flow with adaptive cards. Nicko noted that too many cards made it hard to use.)
- Profit Centres module: the centre register, owners, allocation/shared-cost rules, and cost→revenue links.
- Where GEIDIMCP-46/47/48 live: moved into the module, or kept where they are and linked.

## State as of handover

- Foundry repo created: https://foundry.scale.au/paul/profit-centres (private). The brief is pushed.
- Teams: RJ was briefed. Step 1 was corrected from "new Plane project" to "GEIDIMCP module".
- Not done: the Plane module (RJ to create it), the initiative reconciliation (RJ + Nicko), and the check of other Plane projects for overlap (e.g. FDA2 "Finance Dispatch Automation", FR "Finance Recurring", WARRICHECK).
