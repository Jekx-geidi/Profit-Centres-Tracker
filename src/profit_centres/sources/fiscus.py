"""Fiscus.

Not described anywhere in the reference pack (docs/Profit_Centres_AI_Reference_Pack).
What this source is, who owns it and what access it needs are unconfirmed.
Do not implement until that is written down.
"""

from profit_centres.sources import SourceBlocked


def load(*_args, **_kwargs):
    raise SourceBlocked("Fiscus is not described in the reference pack. Confirm the system, owner and access first.")
