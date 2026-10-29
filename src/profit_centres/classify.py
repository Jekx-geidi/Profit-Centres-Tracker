"""Merge reconciliation imports and classify every bank line (docs/RECONCILIATION_INTEGRATION.md).

Nothing classified here becomes an expense line. A bank line is payment
evidence for an accounting document, a potential expense awaiting
confirmation, a transfer, a credit, an uncertain match, or an exception. Every
line, including superseded and conflicting versions, is written to the
classification file, so nothing leaves the audit record.

Matching itself belongs to the reconciliation source. This module only reads
the source's stated status and matches; it never matches lines on its own.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Iterable

from profit_centres._io import write_rows
from profit_centres.model import (
    ExceptionCategory, ExceptionItem, ExpenseLine, ReconciledTransaction, ReconciliationStatus, TransactionType,
)


class CashClass(StrEnum):
    PAYMENT = "payment"  # settles a matched accounting document; the document is the expense
    POTENTIAL_EXPENSE = "potential_expense"  # reconciled spend with no document; needs confirming
    TRANSFER = "transfer"  # own-account transfer or currency conversion; not spend
    CREDIT = "credit"  # money in; never netted against spend automatically
    UNCERTAIN_MATCH = "uncertain_match"  # source suggests a match it has not confirmed
    EXCLUDED_BY_SOURCE = "excluded_by_source"
    EXCEPTION = "exception"


NEEDS_A_PERSON = (CashClass.POTENTIAL_EXPENSE, CashClass.UNCERTAIN_MATCH, CashClass.EXCEPTION)
CONFLICT_REASON = "different records share this key and source_version; none is used"


@dataclass(frozen=True)
class MergeResult:
    current: list[ReconciledTransaction]
    superseded: list[ReconciledTransaction]
    conflicts: list[ReconciledTransaction]
    duplicates_ignored: int


@dataclass(frozen=True)
class Classified:
    tx: ReconciledTransaction
    version_state: str  # current | superseded | conflict
    cash_class: CashClass | None  # None for superseded versions
    reason: str
    ledger_line_ids: tuple[str, ...] = ()


def _version_key(version: str):
    return (0, int(version), "") if version.isdigit() else (1, 0, version)


def merge(transactions: Iterable[ReconciledTransaction]) -> MergeResult:
    """Safe to repeat: the same row imported twice counts once.

    Same key, newer source_version: the newer one is current and the older is
    kept as superseded. Same key and newest version with different content:
    every copy of that version is a conflict, none is current, and no winner
    is picked. A later version from the source resolves it.
    """
    by_key: dict[tuple[str, str, str], dict[str, ReconciledTransaction]] = defaultdict(dict)
    duplicates = 0
    for tx in transactions:
        if tx.raw_sha256 in by_key[tx.key]:
            duplicates += 1
        else:
            by_key[tx.key][tx.raw_sha256] = tx

    current, superseded, conflicts = [], [], []
    for key in sorted(by_key):
        versions = sorted(by_key[key].values(), key=lambda t: (_version_key(t.source_version), t.raw_sha256))
        newest = versions[-1].source_version
        same_newest = [t for t in versions if t.source_version == newest]
        older = [t for t in versions if t.source_version != newest]
        superseded.extend(older)
        if len(same_newest) > 1:
            conflicts.extend(same_newest)
        else:
            current.append(same_newest[0])
    return MergeResult(current, superseded, conflicts, duplicates)


def classify(merged: MergeResult, ledger: list[ExpenseLine]) -> list[Classified]:
    payments_present = {(t.source_system, t.account_ref, t.source_id) for t in merged.current if t.transaction_type != TransactionType.FEE}
    ledger_by_source: dict[tuple[str, str], list[str]] = defaultdict(list)
    for line in ledger:
        ledger_by_source[(line.source_system, line.source_id)].append(line.line_id)

    conflicted = {t.key for t in merged.conflicts}
    out = [_classify_one(t, payments_present, conflicted, ledger_by_source) for t in merged.current]
    out += [Classified(t, "superseded", None, "replaced by a newer source_version") for t in merged.superseded]
    out += [Classified(t, "conflict", CashClass.EXCEPTION, CONFLICT_REASON) for t in merged.conflicts]
    return sorted(out, key=lambda c: (c.tx.key, _version_key(c.tx.source_version), c.tx.raw_sha256))


def _classify_one(t: ReconciledTransaction, payments_present, conflicted, ledger_by_source) -> Classified:
    def result(cls: CashClass, reason: str, links: tuple[str, ...] = ()) -> Classified:
        return Classified(t, "current", cls, reason, links)

    if t.status == ReconciliationStatus.EXCLUDED:
        return result(CashClass.EXCLUDED_BY_SOURCE, f"excluded by {t.source_system}")
    if t.transaction_type in (TransactionType.TRANSFER, TransactionType.CONVERSION):
        return result(CashClass.TRANSFER, f"{t.transaction_type.value}: not spend; for accounting review")
    if t.direction == "in":
        kind = "refund" if t.transaction_type == TransactionType.REFUND else "money in"
        return result(CashClass.CREDIT, f"{kind}: not netted against spend automatically")
    if t.transaction_type == TransactionType.REFUND:
        return result(CashClass.EXCEPTION, "refund recorded as money out")
    if t.transaction_type == TransactionType.OTHER:
        return result(CashClass.EXCEPTION, "unrecognised transaction type")
    if t.transaction_type == TransactionType.FEE:
        parent = (t.source_system, t.account_ref, t.parent_source_id)
        if parent in conflicted:
            return result(CashClass.EXCEPTION, "fee whose payment is in conflict")
        if parent not in payments_present:
            return result(CashClass.EXCEPTION, "fee whose payment is not in the import")
    if t.status == ReconciliationStatus.SUGGESTED:
        return result(CashClass.UNCERTAIN_MATCH, "match suggested by the source, not confirmed; not counted")
    if t.status == ReconciliationStatus.UNRECONCILED:
        return result(CashClass.EXCEPTION, "not reconciled at the source; not counted as an expense")
    if t.matched:
        links = tuple(sorted(i for d in t.matched for i in ledger_by_source.get((d.system, d.document_id), [])))
        return result(CashClass.PAYMENT, "pays a matched accounting document; the document is the expense", links)
    return result(CashClass.POTENTIAL_EXPENSE, "reconciled spend with no accounting document; confirm before counting")


def exceptions(classified: list[Classified], raised_at: str) -> list[ExceptionItem]:
    info = {
        CashClass.POTENTIAL_EXPENSE: "confirm it is an expense, and which document (or owner) records it",
        CashClass.UNCERTAIN_MATCH: "the reconciliation source's confirmation of the suggested match",
        CashClass.EXCEPTION: "a correction or explanation from the reconciliation source's owner",
    }
    groups: dict[tuple[str, str, str, CashClass, ExceptionCategory], list[str]] = defaultdict(list)
    conflicts: dict[tuple[str, str, str], list[ReconciledTransaction]] = defaultdict(list)
    for c in classified:
        if c.version_state == "conflict":
            conflicts[c.tx.key].append(c.tx)
        elif c.cash_class in NEEDS_A_PERSON:
            unmatched = c.cash_class != CashClass.EXCEPTION or c.tx.status == ReconciliationStatus.UNRECONCILED
            category = ExceptionCategory.BANK_MATCHING if unmatched else ExceptionCategory.SOURCE_DATA
            groups[(c.tx.counterparty_raw or "(no counterparty)", c.tx.entity, c.reason, c.cash_class, category)].append(":".join(c.tx.key))
    items = [
        ExceptionItem(f"{counterparty} @ {entity} (bank)", reason, info[cls], raised_at, "", tuple(sorted(set(keys))), category)
        for (counterparty, entity, reason, cls, category), keys in sorted(groups.items())
    ]
    # One item per conflicting key, naming every copy, so Finance can trace each to its file and row.
    for key, copies in sorted(conflicts.items()):
        first = copies[0]
        where = "; ".join(f"{t.source_file}:{t.source_row} sha256 {t.raw_sha256[:12]}" for t in copies)
        items.append(ExceptionItem(
            f"{first.counterparty_raw or '(no counterparty)'} @ {first.entity} (bank)",
            f"{CONFLICT_REASON} (version {first.source_version}, {len(copies)} copies)",
            f"the source owner issues a corrected record with a newer source_version. Copies: {where}",
            raised_at, "", (":".join(key),), ExceptionCategory.CONFLICTING_RECORDS,
        ))
    return items


CLASSIFICATION_COLUMNS = (
    "source_system", "account_ref", "source_id", "source_version", "version_state", "class", "reason", "entity",
    "date", "direction", "amount", "currency", "transaction_type", "status", "counterparty", "business_unit_ref",
    "matched_documents", "ledger_line_ids", "evidence", "source_file", "source_row", "raw_sha256",
    "mapping_status", "centre_ref",
)


def write_classification(classified: list[Classified], path: Path, resolutions: dict | None = None) -> None:
    """resolutions: raw_sha256 → mappings.Resolution. Lines that are not mapped leave both columns blank."""
    resolutions = resolutions or {}

    def mapping(c):
        r = resolutions.get(c.tx.raw_sha256)
        return (r.status.value, r.centre_ref) if r else ("", "")

    write_rows(path, CLASSIFICATION_COLUMNS, (
        (
            c.tx.source_system, c.tx.account_ref, c.tx.source_id, c.tx.source_version, c.version_state,
            c.cash_class.value if c.cash_class else "", c.reason, c.tx.entity, c.tx.date.isoformat(), c.tx.direction,
            c.tx.amount, c.tx.currency, c.tx.transaction_type.value, c.tx.status.value, c.tx.counterparty_raw,
            c.tx.business_unit_ref, " ".join(f"{d.system}:{d.document_id}" for d in c.tx.matched),
            " ".join(c.ledger_line_ids), c.tx.evidence, c.tx.source_file, c.tx.source_row, c.tx.raw_sha256,
            *mapping(c),
        )
        for c in classified
    ))


def summary_markdown(classified: list[Classified], merged: MergeResult) -> str:
    """Totals cover current records only. Conflicting and superseded versions are counted, never summed."""
    totals: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    counts: dict[str, int] = defaultdict(int)
    for c in classified:
        if c.version_state != "current":
            continue
        counts[c.cash_class.value] += 1
        totals[(c.cash_class.value, c.tx.currency)] += c.tx.amount
    out = [
        "# Reconciliation import", "",
        "No bank line is counted as a confirmed expense. Payments point to the accounting document that is the expense; "
        "potential expenses, uncertain matches and exceptions wait for a person.", "",
        "## Current records", "",
        "Amounts are as the source states them, by class. They are not recognised expense and are not FX-converted.", "",
        "| Class | Records | Amount in source |", "|---|---|---|",
    ]
    for label in sorted(counts):
        money = "; ".join(f"{cur} {t}" for (l, cur), t in sorted(totals.items()) if l == label)
        out.append(f"| {label} | {counts[label]} | {money} |")
    if not counts:
        out.append("| (none) | 0 | |")
    conflict_keys = {t.key for t in merged.conflicts}
    out += [
        "", "## Not totalled", "",
        "| What | Count |", "|---|---|",
        f"| Unresolved conflicts (transactions) | {len(conflict_keys)} |",
        f"| Conflicting records behind them | {len(merged.conflicts)} |",
        f"| Superseded versions kept | {len(merged.superseded)} |",
        f"| Exact duplicate rows ignored | {merged.duplicates_ignored} |", "",
        "A conflict's amounts are excluded from every total and are not an estimate of exposure: no version is chosen. "
        "See exception_queue.csv for where each copy came from.",
    ]
    return "\n".join(out) + "\n"
