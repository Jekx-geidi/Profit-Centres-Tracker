"""WTW / Fiscus: Wise card transactions with Business Unit categorisation (Nicko's).

Fiscus (renamed from WTW on 27 Oct 2026) is a transaction-data tool that helps
Angeli get Wise transaction data. It is not a reconciliation system: it has no
reconciliation status and no link to Xero. Verified at fiscus 5b6edca.

`load_export` reads a CSV downloaded from the Fiscus web app's export
(web/lib/domain/export.ts): UTF-8 with BOM, CRLF lines, RFC 4180 quoting, and
a leading ' added to any field starting with = + - @ tab or CR. It parses and
validates only; business rules live in card_spend.py.

`load` (a live read) stays blocked: no read path is agreed with Nicko
(docs/WTW_FISCUS_INTEGRATION.md). Nothing here contacts Fiscus, Wise or Supabase.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from profit_centres._io import read_rows
from profit_centres.model import CategorisationState, FiscusTransaction
from profit_centres.sources import SourceBlocked

# The export's columns, in order (verified).
COLUMNS = (
    "date", "type", "wise_reference", "parent_reference", "balance", "direction", "net_amount", "currency",
    "payee", "made_by", "description", "business_unit", "status", "note", "categorised_by", "categorised_at",
)
SYDNEY = ZoneInfo("Australia/Sydney")
AMOUNT = re.compile(r"^\d+\.\d{2}$")  # net_amount.toFixed(2); never negative
CURRENCY = re.compile(r"^[A-Z]{3}$")
GUARDED = re.compile(r"^'[=+\-@\t\r]")
FEE_PREFIX = "FEE-"  # ingest/src/map.ts: a fee row's reference is FEE-<payment reference>


@dataclass(frozen=True)
class ExportResult:
    transactions: list[FiscusTransaction]
    errors: list[str] = field(default_factory=list)


def load(*_args, **_kwargs):
    raise SourceBlocked("Live Fiscus read path not agreed with Nicko. Use load_export on a downloaded CSV.")


def unguard(value: str) -> str:
    """Undo the export's spreadsheet guard: "'=x" was "=x" in Fiscus."""
    return value[1:] if GUARDED.match(value) else value


def load_export(path: Path) -> ExportResult:
    transactions: list[FiscusTransaction] = []
    errors: list[str] = []
    for row_number, raw in read_rows(path, COLUMNS):
        row = {c: unguard(raw.get(c, "")) for c in COLUMNS}
        tx, problems = _parse(row, raw, path.name, row_number)
        if problems:
            errors.extend(problems)
        else:
            transactions.append(tx)
    return ExportResult(transactions, errors)


def _timestamp(value: str, column: str, where: str, problems: list[str]) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        problems.append(f"{where}: {column} {value!r} is not an ISO 8601 timestamp")
        return None
    if parsed.tzinfo is None:
        problems.append(f"{where}: {column} {value!r} has no UTC offset")
        return None
    return parsed


def _parse(row: dict[str, str], raw: dict[str, str], filename: str, row_number: int):
    where = f"{filename}:{row_number}"
    problems = [f"{where}: {c} is required" for c in ("date", "type", "wise_reference", "balance", "direction",
                                                          "net_amount", "currency", "status") if not row[c]]
    if problems:
        return None, problems

    stamp = _timestamp(row["date"], "date", where, problems)
    categorised_at = _timestamp(row["categorised_at"], "categorised_at", where, problems) if row["categorised_at"] else None
    if row["type"] not in ("payment", "fee"):
        problems.append(f"{where}: type must be payment or fee")
    if row["direction"] not in ("in", "out"):
        problems.append(f"{where}: direction must be in or out")
    if not AMOUNT.match(row["net_amount"]):
        problems.append(f"{where}: net_amount {row['net_amount']!r} is not a non-negative amount with two decimals")
    if not CURRENCY.match(row["currency"]):
        problems.append(f"{where}: currency {row['currency']!r} is not a three-letter code")

    if row["type"] == "fee":
        if not row["parent_reference"]:
            problems.append(f"{where}: a fee needs its payment's parent_reference")
        elif row["wise_reference"] != FEE_PREFIX + row["parent_reference"]:
            problems.append(f"{where}: fee reference {row['wise_reference']!r} is not {FEE_PREFIX}{row['parent_reference']}")
    elif row["type"] == "payment" and row["parent_reference"]:
        problems.append(f"{where}: a payment cannot have a parent_reference")

    try:
        state = CategorisationState(row["status"])
    except ValueError:
        problems.append(f"{where}: status must be one of {', '.join(s.value for s in CategorisationState)}")
        state = None
    unit = row["business_unit"]
    if state is CategorisationState.UNCATEGORISED and unit:
        problems.append(f"{where}: uncategorised but has Business Unit {unit!r}")
    if state is CategorisationState.UNKNOWN and unit.casefold() != "unknown":
        problems.append(f"{where}: status unknown needs Business Unit \"Unknown\", got {unit!r}")
    if state is CategorisationState.CATEGORISED and (not unit or unit.casefold() == "unknown"):
        problems.append(f"{where}: categorised needs a real Business Unit, got {unit or 'none'!r}")

    if problems:
        return None, problems
    return FiscusTransaction(
        balance=row["balance"], wise_reference=row["wise_reference"], parent_reference=row["parent_reference"],
        transaction_type=row["type"], direction=row["direction"], timestamp_utc=stamp,
        date=stamp.astimezone(SYDNEY).date(), amount=Decimal(row["net_amount"]), currency=row["currency"],
        payee=row["payee"], description=row["description"], business_unit_ref=unit, state=state, note=row["note"],
        categorised_by=row["categorised_by"], categorised_at=categorised_at, made_by_present=bool(row["made_by"]),
        source_file=filename, source_row=row_number,
        raw_sha256=hashlib.sha256(json.dumps({c: raw.get(c, "") for c in COLUMNS}, sort_keys=True).encode("utf-8")).hexdigest(),
    ), []
