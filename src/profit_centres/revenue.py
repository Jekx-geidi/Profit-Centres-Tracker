"""Cost → revenue links (plan 3.4, register side only).

Only `direct_id` and `procurement_link` links with a revenue source ID and
evidence count as hard links. Everything else stays a candidate and is never
reported as hard (plan phase 3 acceptance).

Finding links automatically needs the ConnectWise mirror and a client key
(GEIDIMCP-94), both blocked. Until then links are entered in the register by
hand and this module validates and classifies them.
"""

from __future__ import annotations

from pathlib import Path

from profit_centres._io import read_rows, write_rows
from profit_centres.model import (
    CONFIDENCE_LEVELS, REVENUE_LINK_METHODS, ExceptionCategory, ExceptionItem, ExpenseLine, RevenueLink,
)

COLUMNS = ("cost_line_id", "revenue_source", "revenue_source_id", "customer_key", "method", "confidence", "evidence")


def load_links(path: Path, known_line_ids: set[str] | None = None) -> tuple[list[RevenueLink], list[str]]:
    links: list[RevenueLink] = []
    errors: list[str] = []
    for row_number, row in read_rows(path, COLUMNS):
        where = f"{path.name}:{row_number}"
        problems = [f"{where}: {c} is required" for c in ("cost_line_id", "revenue_source", "method", "confidence") if not row[c]]
        if row["method"] and row["method"] not in REVENUE_LINK_METHODS:
            problems.append(f"{where}: method must be one of {', '.join(REVENUE_LINK_METHODS)}")
        if row["confidence"] and row["confidence"] not in CONFIDENCE_LEVELS:
            problems.append(f"{where}: confidence must be one of {', '.join(CONFIDENCE_LEVELS)}")
        if known_line_ids is not None and row["cost_line_id"] and row["cost_line_id"] not in known_line_ids:
            problems.append(f"{where}: cost_line_id {row['cost_line_id']} is not in the ledger")
        if problems:
            errors.extend(problems)
            continue
        links.append(RevenueLink(**{c: row[c] for c in COLUMNS}))
    return links, errors


def unlinked(lines: list[ExpenseLine], links: list[RevenueLink], in_scope_suppliers: set[str], raised_at: str) -> list[ExceptionItem]:
    """In-scope cost lines with no hard link. Candidates are named, not counted as linked."""
    scope = {s.casefold() for s in in_scope_suppliers}
    hard = {l.cost_line_id for l in links if l.is_hard}
    candidates = {l.cost_line_id for l in links if not l.is_hard}
    exceptions = []
    for line in sorted(lines, key=lambda l: l.line_id):
        if line.supplier.casefold() not in scope or line.line_id in hard:
            continue
        reason = "only a candidate (non-hard) revenue link" if line.line_id in candidates else "no revenue link"
        exceptions.append(ExceptionItem(
            f"{line.supplier} @ {line.entity}", reason,
            "the customer invoice or agreement-addition ID this cost is resold under", raised_at, "", (line.line_id,),
            ExceptionCategory.REVENUE_LINK,
        ))
    return exceptions


def write_link_status(links: list[RevenueLink], path: Path) -> None:
    write_rows(
        path,
        COLUMNS + ("status",),
        ((*(getattr(l, c) for c in COLUMNS), "hard" if l.is_hard else "candidate") for l in sorted(links, key=lambda l: (l.cost_line_id, l.revenue_source_id))),
    )
