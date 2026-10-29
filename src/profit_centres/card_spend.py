"""Wise card spend from WTW/Fiscus: identity, duplicates, entities and exceptions.

Card spend is evidence of money leaving a Wise balance. It is not accounting
expense: the expense is the Xero document, when one exists, and Fiscus has no
link to Xero. So nothing here enters the ledger or any accounting total, and
card spend is never added to accounting expense or to reconciliation-import
bank lines.

Counting once:
- a payment's net amount and its fee are separate rows and each counts once;
- the same row in two exports (same key, same bytes) counts once;
- the same key with different content is a conflict: every copy is kept and
  shown, none is totalled, and none is chosen (the export has no version).

Legal entity comes only from registers/fiscus_balance_entities.csv, which
Finance confirms. Nothing is inferred from a balance label.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path

from profit_centres import mappings
from profit_centres._io import read_rows, write_rows
from profit_centres.mappings import MappingStatus, Resolution
from profit_centres.model import BusinessUnitMapping, ExceptionCategory, ExceptionItem, FiscusTransaction

ENTITY_COLUMNS = ("balance", "entity", "evidence", "approved_by")


def load_balance_entities(path: Path) -> tuple[dict[str, str], list[str]]:
    """Fiscus balance label → legal entity, as Finance confirms it (WTW_FISCUS_INTEGRATION question F2)."""
    entities: dict[str, str] = {}
    errors: list[str] = []
    if not path.exists():
        return entities, errors
    for row_number, row in read_rows(path, ENTITY_COLUMNS):
        where = f"{path.name}:{row_number}"
        missing = [c for c in ENTITY_COLUMNS if not row[c]]
        if missing:
            errors.append(f"{where}: {', '.join(missing)} required")
        elif row["balance"] in entities:
            errors.append(f"{where}: balance {row['balance']!r} is listed twice")
        else:
            entities[row["balance"]] = row["entity"]
    return entities, errors


@dataclass(frozen=True)
class CardSpend:
    current: list[FiscusTransaction]
    conflicts: list[FiscusTransaction]
    duplicates_ignored: int
    resolutions: dict[str, Resolution]  # raw_sha256 → Business Unit mapping, current money-out rows only
    exceptions: list[ExceptionItem]

    def rows(self) -> list[tuple[FiscusTransaction, str]]:
        """Every kept row with its state, in a stable order."""
        out = [(t, "current") for t in self.current] + [(t, "conflict") for t in self.conflicts]
        return sorted(out, key=lambda r: (r[0].key, r[0].raw_sha256))

    def totals(self, period: str) -> dict[str, dict[str, Decimal]]:
        """Per currency, current rows dated in the period (Sydney). Conflicts are never included."""
        out: dict[str, dict[str, Decimal]] = {}
        for t in self.current:
            if t.period != period:
                continue
            buckets = out.setdefault(t.currency, {k: Decimal("0") for k in ("payments", "fees", "card_spend", "credits")})
            bucket = "credits" if t.direction == "in" else ("fees" if t.transaction_type == "fee" else "payments")
            buckets[bucket] += t.amount
        for buckets in out.values():
            buckets["card_spend"] = buckets["payments"] + buckets["fees"]
        return dict(sorted(out.items()))


def build(
    transactions: list[FiscusTransaction],
    balance_entities: dict[str, str],
    unit_mappings: list[BusinessUnitMapping],
    known_categories: dict[str, set[str]] | None,
    raised_at: str,
) -> CardSpend:
    by_key: dict[tuple[str, str, str], dict[str, FiscusTransaction]] = defaultdict(dict)
    duplicates = 0
    for t in transactions:
        if t.raw_sha256 in by_key[t.key]:
            duplicates += 1
        else:
            by_key[t.key][t.raw_sha256] = replace(t, entity=balance_entities.get(t.balance, ""))

    current, conflicts = [], []
    for key in sorted(by_key):
        copies = sorted(by_key[key].values(), key=lambda t: t.raw_sha256)
        (current if len(copies) == 1 else conflicts).extend(copies)

    resolutions = {
        t.raw_sha256: mappings.resolve(t, unit_mappings, known_categories) for t in current if t.direction == "out"
    }
    return CardSpend(current, conflicts, duplicates, resolutions,
                     _exceptions(current, conflicts, resolutions, raised_at))


def _ref(t: FiscusTransaction) -> str:
    return ":".join(t.key)


def _exceptions(current, conflicts, resolutions, raised_at) -> list[ExceptionItem]:
    items: list[ExceptionItem] = []
    payments = {(t.balance, t.wise_reference): t for t in current if t.transaction_type == "payment"}
    conflicted = {(t.balance, t.wise_reference) for t in conflicts}

    grouped: dict[tuple, list[str]] = defaultdict(list)
    for t in current:
        if not t.entity:
            grouped[("entity", t.balance)].append(_ref(t))
        if t.transaction_type == "fee":
            parent = (t.balance, t.parent_reference)
            if parent in conflicted:
                grouped[("fee", "fee whose payment is in conflict")].append(_ref(t))
            elif parent not in payments:
                grouped[("fee", "fee whose payment is not in the export")].append(_ref(t))
            elif payments[parent].business_unit_ref != t.business_unit_ref:
                grouped[("fee", "fee's Business Unit differs from its payment's (Fiscus decision 10 says they match)")].append(_ref(t))
        if t.direction == "in":
            grouped[("credit", "money in on a card export: not netted against spend; for accounting review")].append(_ref(t))
        r = resolutions.get(t.raw_sha256)
        if r is not None and r.status is not MappingStatus.MAPPED:
            grouped[("unit", t.business_unit_ref.strip() or "(none)", r.status)].append(_ref(t))

    for key, refs in sorted(grouped.items(), key=lambda kv: tuple(str(k) for k in kv[0])):
        refs = tuple(sorted(set(refs)))
        if key[0] == "entity":
            items.append(ExceptionItem(
                f"Fiscus balance {key[1]}", "legal entity not confirmed for this Wise balance",
                "Finance confirms the entity in registers/fiscus_balance_entities.csv; it is never inferred from the label",
                raised_at, "", refs, ExceptionCategory.LEGAL_ENTITY))
        elif key[0] == "unit":
            items.append(ExceptionItem(
                f"fiscus Business Unit {key[1]}", *mappings.STATUS_TEXT[key[2]], raised_at, "", refs,
                ExceptionCategory.BUSINESS_UNIT_MAPPING))
        else:
            items.append(ExceptionItem(
                "Fiscus card spend", key[1], "a correction or explanation from the Fiscus owner (Nicko)",
                raised_at, "", refs, ExceptionCategory.SOURCE_DATA))

    by_conflict: dict[tuple[str, str, str], list[FiscusTransaction]] = defaultdict(list)
    for t in conflicts:
        by_conflict[t.key].append(t)
    for key, copies in sorted(by_conflict.items()):
        where = "; ".join(f"{t.source_file}:{t.source_row} sha256 {t.raw_sha256[:12]}" for t in copies)
        items.append(ExceptionItem(
            f"{copies[0].payee or '(no payee)'} (Fiscus)",
            f"the same Fiscus transaction differs between exports ({len(copies)} copies); none is used",
            "which export is current: the export has no version field, so Profit Centres cannot tell. Copies: " + where,
            raised_at, "", (":".join(key),), ExceptionCategory.CONFLICTING_RECORDS))
    return items


COLUMNS = (
    "source_system", "balance", "wise_reference", "parent_reference", "state", "type", "direction",
    "timestamp_utc", "sydney_date", "amount", "currency", "payee", "description", "business_unit",
    "categorisation", "mapping_status", "centre_ref", "entity", "made_by_present", "categorised_by",
    "categorised_at", "source_file", "source_row", "raw_sha256",
)


def write_rows_csv(spend: CardSpend, path: Path) -> None:
    """Every kept row, current and conflicting. The cardholder name is never written."""
    def mapping(t):
        r = spend.resolutions.get(t.raw_sha256)
        return (r.status.value, r.centre_ref) if r else ("", "")

    write_rows(path, COLUMNS, (
        (
            t.source_system, t.balance, t.wise_reference, t.parent_reference, state, t.transaction_type, t.direction,
            t.timestamp_utc.isoformat(), t.date.isoformat(), t.amount, t.currency, t.payee, t.description,
            t.business_unit_ref, t.state.value, *mapping(t), t.entity, "yes" if t.made_by_present else "no",
            t.categorised_by, t.categorised_at.isoformat() if t.categorised_at else "", t.source_file, t.source_row,
            t.raw_sha256,
        )
        for t, state in spend.rows()
    ))
