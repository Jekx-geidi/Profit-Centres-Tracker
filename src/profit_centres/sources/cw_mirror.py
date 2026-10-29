"""ConnectWise Postgres mirror, read through Octelium (`cw-data-readers`).

Blocked (IMPLEMENTATION_PLAN 3.2): Octelium returned 401 from 2026-09-18 and
current access is unconfirmed. Whether agreement additions and procurement
tables are replicated is also unconfirmed. The client key between ConnectWise
company, Xero contact and IT Portal CrmClient waits on GEIDIMCP-94.
"""

from profit_centres.sources import SourceBlocked


def load_agreement_additions(*_args, **_kwargs):
    raise SourceBlocked("ConnectWise mirror access (Octelium cw-data-readers) not confirmed. See IMPLEMENTATION_PLAN 3.2.")


def load_procurement_lines(*_args, **_kwargs):
    raise SourceBlocked("ConnectWise mirror access (Octelium cw-data-readers) not confirmed. See IMPLEMENTATION_PLAN 3.2.")
