"""Business Unit → centre mapping register: registers/business_unit_mappings.csv.

A source system (Fiscus today) owns its Business Unit list and its
categorisation. This register only records how a source's Business Unit name
maps to a centre reference, once Finance approves it. It is not a second
Business Unit list, and it never changes the source.

Only `approved` rows are applied. `proposed` rows are visible but never used.
The production register stays header-only until Finance approves real
mappings, and the centre set itself waits on GEIDIMCP-48.

Four states stay distinct (docs/RECONCILIATION_INTEGRATION.md §9):
uncategorised at the source (no Business Unit), "Unknown" at the source
(parked on purpose), unmapped (a Business Unit with no approved mapping), and
unallocated (an expense line with no centre). "Unknown" is never mapped.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from profit_centres._io import parse_date, parse_optional_date, read_rows
from profit_centres.model import (
    MAPPING_STATUSES, BusinessUnitMapping, ExceptionCategory, ExceptionItem, ReconciledTransaction,
)

COLUMNS = (
    "source_system", "source_business_unit", "centre_ref", "effective_from", "effective_to", "status",
    "evidence", "approved_by",
)
UNKNOWN = "unknown"
CATEGORY_COLUMNS = ("source_system", "business_unit")


def load_source_categories(path: Path) -> tuple[dict[str, set[str]], list[str]]:
    """A snapshot of each source's own Business Unit list (e.g. Fiscus list-business-units).

    Evidence for validation only: the source stays authoritative. Names are
    compared case-insensitively.
    """
    known: dict[str, set[str]] = defaultdict(set)
    errors: list[str] = []
    for row_number, row in read_rows(path, CATEGORY_COLUMNS):
        if not row["source_system"] or not row["business_unit"]:
            errors.append(f"{path.name}:{row_number}: source_system and business_unit are required")
            continue
        known[row["source_system"]].add(row["business_unit"].casefold())
    return dict(known), errors


def load_mappings(path: Path, known: dict[str, set[str]] | None = None) -> tuple[list[BusinessUnitMapping], list[str]]:
    mappings: list[BusinessUnitMapping] = []
    errors: list[str] = []
    seen: dict[tuple[str, ...], int] = {}
    for row_number, row in read_rows(path, COLUMNS):
        where = f"{path.name}:{row_number}"
        problems = [f"{where}: {c} is required" for c in ("source_system", "source_business_unit", "effective_from", "status") if not row[c]]
        status = row["status"]
        if status and status not in MAPPING_STATUSES:
            problems.append(f"{where}: status must be one of {', '.join(MAPPING_STATUSES)}")
        if status in ("proposed", "approved") and not row["centre_ref"]:
            problems.append(f"{where}: centre_ref is required when status is {status}")
        if status == "approved":
            problems += [f"{where}: {c} is required for an approved mapping" for c in ("evidence", "approved_by") if not row[c]]
        if row["source_business_unit"].casefold() == UNKNOWN and status != "rejected":
            problems.append(f"{where}: \"Unknown\" is the source's parked state and is never mapped to a centre")
        if (known is not None and row["source_system"] in known and row["source_business_unit"]
                and row["source_business_unit"].casefold() not in known[row["source_system"]]):
            problems.append(f"{where}: {row['source_business_unit']!r} is not in {row['source_system']}'s Business Unit list")
        start = end = None
        try:
            start = parse_date(row["effective_from"]) if row["effective_from"] else None
            end = parse_optional_date(row["effective_to"])
        except ValueError as exc:
            problems.append(f"{where}: {exc}")
        if start and end and end < start:
            problems.append(f"{where}: effective_to is before effective_from")
        signature = tuple(row[c] for c in COLUMNS)
        if signature in seen:
            problems.append(f"{where}: duplicate of row {seen[signature]}")
        seen.setdefault(signature, row_number)
        if problems or start is None:
            errors.extend(problems)
            continue
        mappings.append(BusinessUnitMapping(
            source_system=row["source_system"], source_business_unit=row["source_business_unit"],
            centre_ref=row["centre_ref"], effective_from=start, effective_to=end, status=status,
            evidence=row["evidence"], approved_by=row["approved_by"], source=where,
        ))
    errors.extend(_overlaps(mappings, path.name))
    return mappings, errors


def _overlaps(mappings: list[BusinessUnitMapping], filename: str) -> list[str]:
    """Two approved (or two proposed) mappings for one Business Unit may not be in force on the same day."""
    groups: dict[tuple[str, str, str], list[BusinessUnitMapping]] = defaultdict(list)
    for m in mappings:
        if m.status != "rejected":
            groups[(m.status, m.source_system, m.source_business_unit.casefold())].append(m)
    errors = []
    for (status, system, unit), group in sorted(groups.items()):
        group.sort(key=lambda m: m.effective_from)
        for a, b in zip(group, group[1:]):
            if a.effective_to is None or b.effective_from <= a.effective_to:
                errors.append(f"{filename}: overlapping {status} mappings for {system} {unit!r} ({a.source} and {b.source})")
    return errors


class MappingStatus(StrEnum):
    MAPPED = "mapped"
    UNCATEGORISED = "uncategorised_at_source"
    UNKNOWN_AT_SOURCE = "unknown_at_source"
    NOT_IN_SOURCE_LIST = "not_in_source_list"
    PROPOSAL_ONLY = "proposed_not_approved"
    UNMAPPED = "unmapped"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True)
class Resolution:
    status: MappingStatus
    centre_ref: str = ""
    mapping_source: str = ""


def resolve(tx: ReconciledTransaction, mappings: list[BusinessUnitMapping], known: dict[str, set[str]] | None) -> Resolution:
    unit = tx.business_unit_ref.strip()
    if not unit:
        return Resolution(MappingStatus.UNCATEGORISED)
    if unit.casefold() == UNKNOWN:
        return Resolution(MappingStatus.UNKNOWN_AT_SOURCE)
    if known is not None and tx.source_system in known and unit.casefold() not in known[tx.source_system]:
        return Resolution(MappingStatus.NOT_IN_SOURCE_LIST)
    same = [m for m in mappings if m.source_system == tx.source_system
            and m.source_business_unit.casefold() == unit.casefold() and m.in_force(tx.date)]
    approved = [m for m in same if m.status == "approved"]
    if len(approved) == 1:
        return Resolution(MappingStatus.MAPPED, approved[0].centre_ref, approved[0].source)
    if len(approved) > 1:
        return Resolution(MappingStatus.AMBIGUOUS)
    if any(m.status == "proposed" for m in same):
        return Resolution(MappingStatus.PROPOSAL_ONLY)
    return Resolution(MappingStatus.UNMAPPED)


# Bank lines that are spend, or might be. Transfers, credits, exclusions and
# superseded or conflicting versions are not mapped.
MAPPED_CLASSES = ("payment", "potential_expense", "uncertain_match", "exception")


def resolve_bank_lines(classified, mappings, known) -> dict[str, Resolution]:
    """raw_sha256 → Resolution, for current money-out lines only."""
    return {
        c.tx.raw_sha256: resolve(c.tx, mappings, known)
        for c in classified
        if c.version_state == "current" and c.tx.direction == "out" and c.cash_class and c.cash_class.value in MAPPED_CLASSES
    }


STATUS_TEXT = {
    MappingStatus.UNCATEGORISED: ("no Business Unit at the source (uncategorised)",
                                  "the source categorises it; Profit Centres never sets a Business Unit"),
    MappingStatus.UNKNOWN_AT_SOURCE: ("parked as \"Unknown\" at the source",
                                      "the source places it in a real Business Unit; \"Unknown\" is never mapped"),
    MappingStatus.NOT_IN_SOURCE_LIST: ("Business Unit is not in the source's list snapshot",
                                       "a current snapshot of the source's list, or a correction at the source"),
    MappingStatus.PROPOSAL_ONLY: ("mapping is proposed, not approved by Finance", "Finance approval of the mapping"),
    MappingStatus.UNMAPPED: ("no mapping for this Business Unit", "a Finance-approved mapping to a centre (GEIDIMCP-48)"),
    MappingStatus.AMBIGUOUS: ("more than one approved mapping in force", "a fix to registers/business_unit_mappings.csv"),
}


def exceptions(classified, resolutions: dict[str, Resolution], raised_at: str) -> list[ExceptionItem]:
    groups: dict[tuple[str, str, MappingStatus], list[str]] = defaultdict(list)
    for c in classified:
        r = resolutions.get(c.tx.raw_sha256)
        if r is not None and r.status != MappingStatus.MAPPED:
            groups[(c.tx.source_system, c.tx.business_unit_ref.strip() or "(none)", r.status)].append(":".join(c.tx.key))
    return [
        ExceptionItem(f"{system} Business Unit {unit}", *STATUS_TEXT[status], raised_at, "", tuple(sorted(set(keys))),
                      ExceptionCategory.BUSINESS_UNIT_MAPPING)
        for (system, unit, status), keys in sorted(groups.items())
    ]
