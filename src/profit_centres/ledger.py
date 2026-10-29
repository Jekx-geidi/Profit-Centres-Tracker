"""Expense ledger, coverage statement and supplier-account view (plan 1.4, 1.5).

Outputs are sorted by stable keys so the same input gives byte-identical files.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Iterable

from profit_centres._io import write_rows
from profit_centres.model import ExpenseLine

LEDGER_COLUMNS = (
    "line_id", "source_system", "source_id", "line_index", "entity", "date", "supplier",
    "account_code", "description", "amount", "currency", "withholding_tax", "tracking",
    "recurring_class", "internal_or_passthrough",
)


def write_ledger(lines: Iterable[ExpenseLine], path: Path) -> None:
    write_rows(
        path,
        LEDGER_COLUMNS,
        (
            (
                l.line_id, l.source_system, l.source_id, l.line_index, l.entity, l.date.isoformat(), l.supplier,
                l.account_code, l.description, l.amount, l.currency, l.withholding_tax, l.tracking,
                l.recurring_class, l.internal_or_passthrough,
            )
            for l in sorted(lines, key=lambda l: l.line_id)
        ),
    )


def write_supplier_accounts(lines: Iterable[ExpenseLine], path: Path) -> None:
    """One row per supplier per entity, so multiple billing accounts are visible."""
    groups: dict[tuple[str, str], list[ExpenseLine]] = defaultdict(list)
    for l in lines:
        groups[(l.supplier, l.entity)].append(l)
    rows = []
    for (supplier, entity), group in sorted(groups.items()):
        totals = _totals_by_currency(group)
        rows.append((
            supplier, entity, len(group), len({l.period for l in group}),
            min(l.date for l in group).isoformat(), max(l.date for l in group).isoformat(),
            "; ".join(f"{c} {t}" for c, t in totals.items()),
        ))
    write_rows(path, ("supplier", "entity", "line_count", "distinct_months", "first_date", "last_date", "totals"), rows)


def coverage_markdown(lines: list[ExpenseLine], source_name: str, baseline_start: date | None = None) -> str:
    """Per-entity coverage. Gaps are stated, not hidden (plan 1.4 acceptance)."""
    by_entity: dict[str, list[ExpenseLine]] = defaultdict(list)
    for l in lines:
        by_entity[l.entity].append(l)

    out = [f"# Coverage: {source_name}", ""]
    if baseline_start:
        out += [f"Baseline start: {baseline_start.isoformat()}", ""]
    out += ["| Entity | Lines | First date | Last date | Totals (not FX-converted) | Gap |", "|---|---|---|---|---|---|"]
    for entity in sorted(by_entity):
        group = by_entity[entity]
        first = min(l.date for l in group)
        last = max(l.date for l in group)
        gap = ""
        if baseline_start and first > baseline_start:
            gap = f"No lines from {baseline_start.isoformat()} to {first.isoformat()}. Treat as incomplete."
        totals = "; ".join(f"{c} {t}" for c, t in _totals_by_currency(group).items())
        out.append(f"| {entity} | {len(group)} | {first.isoformat()} | {last.isoformat()} | {totals} | {gap} |")
    if not by_entity:
        out.append("| (none) | 0 | | | | Source contained no expense lines |")
    return "\n".join(out) + "\n"


def _totals_by_currency(lines: Iterable[ExpenseLine]) -> dict[str, Decimal]:
    totals: dict[str, Decimal] = defaultdict(Decimal)
    for l in lines:
        totals[l.currency] += l.amount
    return dict(sorted(totals.items()))
