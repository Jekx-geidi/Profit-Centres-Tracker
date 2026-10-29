"""Xero, read through the gateway Xero MCPs or (later) the GEIDIMCP-103 replica.

Blocked. Use sources.cost_review_v0 for the MVP. Do not page Xero history
through MCP: it fails at about 433 pages (GEIDIMCP-46, 2026-10-12) and Paul
stopped exhaustive scans on 2026-10-13. History comes from the replica once
GEIDIMCP-103 is accepted. Bank transactions stay with Suzyn's allow-listed
role and are never read here.
"""

from profit_centres.sources import SourceBlocked


def load_bills(*_args, **_kwargs):
    raise SourceBlocked("Xero history waits on the GEIDIMCP-103 replica. Use the v0 export (sources.cost_review_v0).")


def load_sales_invoices(*_args, **_kwargs):
    raise SourceBlocked("Xero sales invoices (cost→revenue, phase 3) wait on the GEIDIMCP-103 replica and GEIDIMCP-94.")
