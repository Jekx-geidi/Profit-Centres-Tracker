"""Owner register: load, validate, apply to the ledger (plan 2.1, 2.2).

An owner is never inferred. A line has an owner only when the register,
which is PR-reviewed, names one with evidence.
"""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from profit_centres._io import parse_date, parse_optional_date, read_rows, write_rows
from profit_centres.model import CONFIDENCE_LEVELS, ExceptionCategory, ExceptionItem, ExpenseLine, OwnerAssignment

COLUMNS = (
    "subject", "entity", "owner_upn", "centre_ref", "evidence", "confidence",
    "effective_from", "effective_to", "assigned_by",
)
UPN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def load_owners(path: Path) -> tuple[list[OwnerAssignment], list[str]]:
    """Return the valid assignments and every validation error found."""
    owners: list[OwnerAssignment] = []
    errors: list[str] = []
    for row_number, row in read_rows(path, COLUMNS):
        where = f"{path.name}:{row_number}"
        problems = [f"{where}: {c} is required" for c in ("subject", "owner_upn", "evidence", "confidence", "effective_from", "assigned_by") if not row[c]]
        if row["owner_upn"] and not UPN.match(row["owner_upn"]):
            problems.append(f"{where}: owner_upn {row['owner_upn']!r} is not a UPN (name@domain)")
        if row["confidence"] and row["confidence"] not in CONFIDENCE_LEVELS:
            problems.append(f"{where}: confidence must be one of {', '.join(CONFIDENCE_LEVELS)}")
        try:
            start = parse_date(row["effective_from"]) if row["effective_from"] else None
            end = parse_optional_date(row["effective_to"])
        except ValueError as exc:
            problems.append(f"{where}: {exc}")
            start = end = None
        if start and end and end < start:
            problems.append(f"{where}: effective_to is before effective_from")
        if problems or start is None:
            errors.extend(problems)
            continue
        owners.append(OwnerAssignment(
            subject=row["subject"], entity=row["entity"], owner_upn=row["owner_upn"].lower(),
            evidence=row["evidence"], confidence=row["confidence"], effective_from=start,
            effective_to=end, assigned_by=row["assigned_by"], centre_ref=row["centre_ref"],
        ))
    errors.extend(_overlaps(owners, path.name))
    return owners, errors


def _overlaps(owners: list[OwnerAssignment], filename: str) -> list[str]:
    groups: dict[tuple[str, str], list[OwnerAssignment]] = defaultdict(list)
    for o in owners:
        groups[(o.subject.casefold(), o.entity)].append(o)
    errors = []
    for (subject, entity), group in sorted(groups.items()):
        group.sort(key=lambda o: o.effective_from)
        for a, b in zip(group, group[1:]):
            if a.effective_to is None or b.effective_from <= a.effective_to:
                errors.append(f"{filename}: overlapping owners for {subject!r} ({entity or 'all entities'}) from {b.effective_from}")
    return errors


def apply_owners(
    lines: list[ExpenseLine], owners: list[OwnerAssignment], raised_at: str
) -> tuple[dict[str, OwnerAssignment], list[ExceptionItem]]:
    """Map line_id → owner. Unowned, conflicting and low-confidence lines become exceptions.

    An entity-specific assignment takes precedence over an all-entities one.
    """
    owned: dict[str, OwnerAssignment] = {}
    issues: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for line in lines:
        matches = [o for o in owners if o.covers(line)]
        specific = [o for o in matches if o.entity]
        matches = specific or matches
        upns = {o.owner_upn for o in matches}
        key = (line.supplier, line.entity)
        if not matches:
            issues[key + ("unowned",)].append(line.line_id)
        elif len(upns) > 1:
            issues[key + ("conflict",)].append(line.line_id)
        else:
            owner = matches[0]
            owned[line.line_id] = owner
            if owner.confidence == "low":
                issues[key + ("low",)].append(line.line_id)

    needed = {
        "unowned": ("no owner in registers/owners.csv", "a named owner with evidence, or a 'group cost, not owned' ruling"),
        "conflict": ("more than one owner covers these lines", "which assignment is correct; fix the overlap in registers/owners.csv"),
        "low": ("owner assignment is low confidence", "confirmation from the proposed owner"),
    }
    exceptions = []
    for (supplier, entity, kind), line_ids in sorted(issues.items()):
        reason, info = needed[kind]
        owner = owned[line_ids[0]].owner_upn if kind == "low" else ""
        exceptions.append(ExceptionItem(
            f"{supplier} @ {entity}", reason, info, raised_at, owner, tuple(sorted(line_ids)), ExceptionCategory.OWNERSHIP,
        ))
    return owned, exceptions


def write_exception_queue(exceptions: list[ExceptionItem], path: Path) -> None:
    write_rows(
        path,
        ("category", "subject", "reason", "information_needed", "raised_at", "owner", "line_count", "line_ids"),
        (
            (e.category.value, e.subject, e.reason, e.information_needed, e.raised_at, e.owner, len(e.line_ids), " ".join(e.line_ids))
            for e in sorted(exceptions, key=lambda e: (e.category.value, e.subject, e.reason))
        ),
    )
