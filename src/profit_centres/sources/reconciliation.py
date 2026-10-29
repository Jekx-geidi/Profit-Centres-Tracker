"""Reconciliation sources: a typed interface and a local CSV adapter.

No reconciliation source is identified: WTW/Fiscus, once thought to be one, is
a transaction-data tool with no matching (docs/RECONCILIATION_INTEGRATION.md
§1) and has its own adapter (sources/fiscus.py). This interface is kept for a
future source that states matches, such as Xero bank reconciliation via the
GEIDIMCP-103 replica. No endpoint, database or MCP tool is assumed here;
CsvReconciliationSource reads a local file in the proposed interchange format
and is tested against synthetic fixtures only.

Rows that fail validation are returned as errors, never dropped.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from profit_centres._io import parse_date, parse_decimal, read_rows
from profit_centres.model import (
    CONFIDENCE_LEVELS, DocumentRef, ReconciledTransaction, ReconciliationStatus, TransactionType,
)

COLUMNS = (
    "source_system", "account_ref", "source_id", "source_version", "entity", "date", "direction", "amount",
    "currency", "transaction_type", "status", "counterparty", "description", "parent_source_id",
    "business_unit_ref", "matched_system", "matched_document_id", "match_method", "match_confidence", "evidence",
)
REQUIRED = (
    "source_system", "account_ref", "source_id", "source_version", "entity", "date", "direction", "amount",
    "currency", "transaction_type", "status",
)


@dataclass(frozen=True)
class FetchResult:
    transactions: list[ReconciledTransaction]
    errors: list[str] = field(default_factory=list)


class ReconciliationSource(Protocol):
    """Read-only. Implementations never write to the source system."""

    def fetch(self, entity: str | None = None, period: str | None = None) -> FetchResult: ...


class CsvReconciliationSource:
    def __init__(self, path: Path):
        self.path = path

    def fetch(self, entity: str | None = None, period: str | None = None) -> FetchResult:
        transactions: list[ReconciledTransaction] = []
        errors: list[str] = []
        for row_number, row in read_rows(self.path, COLUMNS):
            tx, problems = _parse(row, f"{self.path.name}:{row_number}", self.path.name, row_number)
            if problems:
                errors.extend(problems)
            elif (entity is None or tx.entity == entity) and (period is None or tx.date.strftime("%Y-%m") == period):
                transactions.append(tx)
        return FetchResult(transactions, errors)


def _parse(row: dict[str, str], where: str, filename: str, row_number: int):
    problems = [f"{where}: {c} is required" for c in REQUIRED if not row[c]]
    if problems:
        return None, problems

    def enum(cls, column):
        try:
            return cls(row[column])
        except ValueError:
            problems.append(f"{where}: {column} must be one of {', '.join(m.value for m in cls)}")

    tx_type = enum(TransactionType, "transaction_type")
    status = enum(ReconciliationStatus, "status")
    if row["direction"] not in ("in", "out"):
        problems.append(f"{where}: direction must be in or out")
    try:
        amount = parse_decimal(row["amount"])
        if amount < 0:
            problems.append(f"{where}: amount must not be negative; direction gives the sign")
    except ValueError as exc:
        problems.append(f"{where}: {exc}")
    try:
        tx_date = parse_date(row["date"])
    except ValueError as exc:
        problems.append(f"{where}: {exc}")

    matched: tuple[DocumentRef, ...] = ()
    doc_ids = [d.strip() for d in row["matched_document_id"].split(";") if d.strip()]
    if doc_ids:
        missing = [c for c in ("matched_system", "match_method", "match_confidence") if not row[c]]
        if missing:
            problems.append(f"{where}: a match needs {', '.join(missing)}")
        elif row["match_confidence"] not in CONFIDENCE_LEVELS:
            problems.append(f"{where}: match_confidence must be one of {', '.join(CONFIDENCE_LEVELS)}")
        else:
            matched = tuple(DocumentRef(row["matched_system"], d, row["match_method"], row["match_confidence"]) for d in doc_ids)
    if status == ReconciliationStatus.SUGGESTED and not doc_ids:
        problems.append(f"{where}: status suggested needs the suggested matched_document_id")
    if status == ReconciliationStatus.UNRECONCILED and doc_ids:
        problems.append(f"{where}: an unreconciled row cannot carry a match; use suggested or reconciled")
    if problems:
        return None, problems

    return ReconciledTransaction(
        source_system=row["source_system"], account_ref=row["account_ref"], source_id=row["source_id"],
        source_version=row["source_version"], entity=row["entity"], date=tx_date, direction=row["direction"],
        amount=amount, currency=row["currency"].upper(), transaction_type=tx_type, status=status,
        counterparty_raw=row["counterparty"], description=row["description"],
        parent_source_id=row["parent_source_id"], business_unit_ref=row["business_unit_ref"], matched=matched,
        evidence=row["evidence"], source_file=filename, source_row=row_number,
        raw_sha256=hashlib.sha256(json.dumps({c: row[c] for c in COLUMNS}, sort_keys=True).encode("utf-8")).hexdigest(),
    ), []
