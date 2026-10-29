# Profit Centres: questions for Nicko and Suzyn

**Date:** 2026-10-26. From Reil Jake Engaña. Each question says why it matters and what it blocks. Questions marked **★** block coding beyond the scaffold.

## For Nicko (Rey Nicko Santos): technical and program

### ReconcillyBot / CillyBot

1. **★ Where is the ReconcillyBot source repo, and is the Plane project WTW (Wise Transaction Workflow) the same thing?** The WTW tickets (n8n, Supabase, adaptive cards, one-active-card guard and five-item cap) look like it, but nothing names it ReconcillyBot. *Blocks: the approval integration design.*
2. **★ Do you agree with the proposed split** in [INTEGRATION_MATRIX.md §7](INTEGRATION_MATRIX.md#7-reconcillybot--profit-centres-responsibility-matrix)? In short: CillyBot keeps reconciliation and (optionally) the card UI. Profit Centres owns owners, approval rules and records, allocation rules and cost→revenue links. *Blocks: Phase 4.*
3. If CillyBot hosts the approval UI, would **one monthly digest card per owner** solve the "too many cards" problem? Can the callback carry a batch of decisions?
4. Which **MCP tools** do you plan for CillyBot, and will they go through the janus gateway? We want to avoid two finance MCPs exposing overlapping data.

### GEIDIMCP tracer bullet

5. **★ Should GEIDIMCP-46/47/48 move into the new "Profit Centres" module, or stay in "6. Finance tracer bullet" and be linked?** (HANDOVER leaves this open.)
6. **GEIDIMCP-48 is overdue (target 16 Oct).** Is a provisional cost-centre set possible soon? Owners can be assigned by person first, but not by centre.
7. **WTW-75 "Decide the real Business Unit list"** vs **GEIDIMCP-48 "no other list of cost centres outside Xero/Omega/the model".** Should WTW's `business_units` be seeded from the GEIDIMCP-48 outcome? I hold WTW-80 (seeding) and won't seed it until we agree.
8. **GEIDIMCP-103 (Xero → Postgres replica spike) is unassigned.** Who will own it, and roughly when? Profit Centres' reliable 12-month history depends on it.
9. **GEIDIMCP-11 (my Entra export) is marked Blocked.** Can you confirm the blocker (Ivan/Evgeny approval?), and may I add **licence SKUs and per-user licence assignments** to its scope for the seat reconciliation in GEIDIMCP-47?

### Access (read-only only)

10. Can I get **read access to Plane projects RECONCILE, FR, FDA2 and WARRICHECK** (all return 403 for me)? HANDOVER asks me to check them for overlap.
11. Is the **ConnectWise mirror reachable via Octelium** now? The 401 was reported 18 Sep. Can I be added to `cw-data-readers`? Are agreement additions and procurement tables replicated?
12. Where does the **Xero MCP gateway source** (`docker/xero-mcp/gateway.mjs`) live, so I can verify tool behaviour rather than rely on ticket comments?

## For Suzyn (Suzyn Shih): finance and accounting

### Scope and authority

13. **★ Which legal entities are in scope for Profit Centres?** The brief says "across the group". The cost-review ruling (8 Oct) kept JAB and Zanovar out. Should Profit Centres start with Geidi IT Services and Geidi Pty Ltd only, as a pilot?
14. **★ Are you the finance lead who signs off accounting treatment** (the brief asks who this is)? If not, who is?
15. **Which reporting period is the first baseline?** The brief defaults to the last 12 complete months (Oct 2025 – Sep 2026). Geidi Pty Ltd data via the MCP currently reaches back only to 18 Dec 2025.
16. **Who has confirmed authority to own each centre and approve spending?** The brief forbids inferring this from job titles. Is there an existing delegation-of-authority list?

### Data and classification

17. **Internal vs customer pass-through.** Gina is waiting on this for GEIDIMCP-46 (Geidi Pty Ltd, JAB, Zanovar). Can Profit Centres reuse your classification directly once it's done?
18. **Spend outside Xero bills** (Wise, cards, direct debits, PH government fees). You are the only user allowed `list-bank-transactions`. Would you be willing to run a monthly extract that keeps **supplier names and amounts only** (no staff pay), so owners can see that spend too?
19. **Existing Xero tracking categories.** Which exist per organisation today, and are any already used as departments or cost centres?
20. **Which costs should stay at group level** rather than be owned or allocated (e.g. rent, insurance, audit fees, loan interest)?
21. **What should "approval" mean for an owner?** Possible meanings: *"I recognise and still need this"* (management accountability), or a payment control? The brief says center ownership does not grant payment authority. Confirm that monthly approval here is management accountability only.
22. **Standing rules.** Is "approve for up to 6 months unless the amount rises more than X%" acceptable? What tolerance (X)? Any suppliers that must never be auto-approved?

### Revenue and margin

23. For Paul's **$4 → $5 Microsoft licence example**: is the customer resale billed from **ConnectWise agreements** (synced to Xero), or invoiced directly in Xero? Which distributor bills are the cost side (Pax8, Dicker, Ingram, Microsoft CSP)?
24. Should **margin by customer** be visible as widely as costs? Paul's transparency principle (23 Sep) covered costs and excluded staff pay. Margin was not addressed.
25. How should **intercompany recharges** between Geidi Pty Ltd and Geidi IT Services (Cebu) be treated, so they are never counted as group revenue or double-counted as cost?

## For both

26. Would a **monthly Plane page plus a signed approval comment** be an acceptable MVP before any card integration?
27. Is there anything you **already track by hand** (spreadsheets, Sheets, emails) that does part of this today, which Profit Centres should reuse rather than replace?
