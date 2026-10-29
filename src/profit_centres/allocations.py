"""Shared-cost splits with a documented driver and rounding (brief §4).

Rounding: each share is truncated to the cent, then leftover cents go one at
a time to the largest remainders (ties by centre name). The shares always sum
to the original amount exactly.

There is no default driver. Revenue, headcount and an even split are not
assumed (brief §4); the caller supplies the driver quantities and names them.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

CENT = Decimal("0.01")


@dataclass(frozen=True)
class Split:
    centre_ref: str
    driver_quantity: Decimal
    share_pct: Decimal
    amount: Decimal


def split(amount: Decimal, driver: str, quantities: dict[str, Decimal]) -> list[Split]:
    if not driver:
        raise ValueError("a split needs a named driver (brief: no split without a documented basis)")
    if not quantities:
        raise ValueError("a split needs at least one centre")
    if any(q < 0 for q in quantities.values()):
        raise ValueError("driver quantities cannot be negative")
    total = sum(quantities.values(), Decimal("0"))
    if total == 0:
        raise ValueError(f"driver {driver!r} has zero total quantity")

    sign = -1 if amount < 0 else 1
    magnitude = abs(amount).quantize(CENT)
    exact = {c: magnitude * q / total for c, q in quantities.items()}
    floored = {c: v.quantize(CENT, rounding=ROUND_DOWN) for c, v in exact.items()}
    leftover = int((magnitude - sum(floored.values(), Decimal("0"))) / CENT)
    for centre in sorted(exact, key=lambda c: (-(exact[c] - floored[c]), c))[:leftover]:
        floored[centre] += CENT

    return [
        Split(c, quantities[c], (quantities[c] / total * 100).quantize(Decimal("0.0001")), sign * floored[c])
        for c in sorted(quantities)
    ]
