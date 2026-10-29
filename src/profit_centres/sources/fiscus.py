"""Fiscus (Nicko's system, formerly WTW): Wise card spend by Business Unit.

Verified 2026-10-29 from Plane project FIS and foundry.scale.au/geidi/dev-team/fiscus
at 5b6edca: Wise card payments (money out only) land in Supabase every 15
minutes; the key is (balance_id, wise_reference), fee rows are FEE-<ref>
linked to their payment; Fiscus keeps the Business Unit and its change audit.
It has no reconciliation status and no Xero link.

Blocked: no agreed read path for Profit Centres yet (a Reviewer CSV export or
the MCP, docs/RECONCILIATION_INTEGRATION.md §5). When agreed, map its rows to
ReconciledTransaction and reuse classify.py; never write back to Fiscus.
"""

from profit_centres.sources import SourceBlocked


def load(*_args, **_kwargs):
    raise SourceBlocked("Fiscus read path not agreed with Nicko. See docs/RECONCILIATION_INTEGRATION.md.")
