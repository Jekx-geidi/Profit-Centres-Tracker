"""Microsoft Entra (Graph), read-only: licence SKUs, seat assignment, owner identity.

Blocked (IMPLEMENTATION_PLAN 2.4): GEIDIMCP-11 is Blocked and its scope does
not yet include `subscribedSkus` or per-user `assignedLicenses`. Needs Ivan
and Evgeny's approval and an app registration whose secret lives in the
approved vault, never in this repo.
"""

from profit_centres.sources import SourceBlocked


def load_subscribed_skus(*_args, **_kwargs):
    raise SourceBlocked("Entra licence reads need GEIDIMCP-11 unblocked and its scope extended. See IMPLEMENTATION_PLAN 2.4.")


def resolve_upn(*_args, **_kwargs):
    raise SourceBlocked("Entra identity lookup needs GEIDIMCP-11 unblocked. Owner UPNs are format-checked only until then.")
