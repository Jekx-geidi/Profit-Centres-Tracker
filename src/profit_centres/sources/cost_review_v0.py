"""Load the GEIDIMCP-46 v0 cost-review export into canonical ExpenseLines.

Reads a file that already exists. It never re-scans Xero (Paul, 2026-10-13).

[A] The real export (`output/cost-review-v0.csv`) has not been seen yet
(IMPLEMENTATION_PLAN 0.4). V0_COLUMNS maps our field names to its column
headers. Adjust the mapping, not the loader, once the file is in hand.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from profit_centres._io import RowError, parse_date, parse_decimal, read_rows
from profit_centres.model import ExceptionItem, ExpenseLine, make_line_id

SOURCE_SYSTEM = "xero"
WITHHOLDING_TAX_ACCOUNT = "2-101"

V0_COLUMNS = {
    "entity": "entity",
    "source_id": "invoice_id",
    "line_index": "line_number",
    "date": "date",
    "supplier": "supplier",
    "account_code": "account_code",
    "description": "description",
    "amount": "amount",
    "currency": "currency",
    "tracking": "tracking",
    "recurring_class": "recurring_class",
    "internal_or_passthrough": "internal_or_passthrough",
}
REQUIRED = ("entity", "source_id", "line_index", "date", "supplier", "account_code", "amount", "currency")


@dataclass(frozen=True)
class LoadResult:
    lines: list[ExpenseLine]
    exceptions: list[ExceptionItem]


def load(path: Path, columns: dict[str, str] = V0_COLUMNS) -> LoadResult:
    rows = read_rows(path, [columns[f] for f in REQUIRED])
    get = lambda row, f: row.get(columns[f], "")  # noqa: E731

    parsed: list[tuple[int, dict[str, str]]] = []
    for row_number, row in rows:
        for f in REQUIRED:
            if not get(row, f):
                raise RowError(path, row_number, f"empty {columns[f]}")
        parsed.append((row_number, row))

    # Withholding tax is held in its own column on the bill's first expense
    # line, as v0 does, so it never counts as spend.
    wht: dict[tuple[str, str], Decimal] = {}
    wht_rows: dict[tuple[str, str], int] = {}
    expense_rows = []
    for row_number, row in parsed:
        key = (get(row, "entity"), get(row, "source_id"))
        if get(row, "account_code") == WITHHOLDING_TAX_ACCOUNT:
            wht[key] = wht.get(key, Decimal("0")) + _amount(path, row_number, get(row, "amount"))
            wht_rows.setdefault(key, row_number)
        else:
            expense_rows.append((row_number, row, key))

    lines: list[ExpenseLine] = []
    seen_ids: dict[str, int] = {}
    wht_attached: set[tuple[str, str]] = set()
    for row_number, row, key in sorted(expense_rows, key=lambda r: (r[2], _index(path, r[0], get(r[1], "line_index")))):
        index = _index(path, row_number, get(row, "line_index"))
        line_id = make_line_id(SOURCE_SYSTEM, key[0], key[1], index)
        if line_id in seen_ids:
            raise RowError(path, row_number, f"duplicate line (same entity, invoice and line number as row {seen_ids[line_id]})")
        seen_ids[line_id] = row_number
        try:
            line_date = parse_date(get(row, "date"))
        except ValueError as exc:
            raise RowError(path, row_number, str(exc)) from exc
        withholding = Decimal("0")
        if key in wht and key not in wht_attached:
            withholding = wht[key]
            wht_attached.add(key)
        lines.append(
            ExpenseLine(
                line_id=line_id,
                source_system=SOURCE_SYSTEM,
                source_id=key[1],
                line_index=index,
                entity=key[0],
                supplier=get(row, "supplier"),
                account_code=get(row, "account_code"),
                description=get(row, "description"),
                amount=_amount(path, row_number, get(row, "amount")),
                currency=get(row, "currency").upper(),
                date=line_date,
                tracking=get(row, "tracking"),
                recurring_class=get(row, "recurring_class"),
                internal_or_passthrough=get(row, "internal_or_passthrough"),
                withholding_tax=withholding,
            )
        )

    exceptions = [
        ExceptionItem(
            subject=f"{entity} / {source_id}",
            reason=f"withholding tax ({WITHHOLDING_TAX_ACCOUNT}) with no expense line on the same bill",
            information_needed="the bill's expense lines, or confirmation this is a standalone tax adjustment",
            raised_at=f"{path.name}:{wht_rows[(entity, source_id)]}",
        )
        for entity, source_id in sorted(set(wht) - wht_attached)
    ]
    return LoadResult(sorted(lines, key=lambda l: l.line_id), exceptions)


def _amount(path: Path, row_number: int, value: str) -> Decimal:
    try:
        return parse_decimal(value)
    except ValueError as exc:
        raise RowError(path, row_number, str(exc)) from exc


def _index(path: Path, row_number: int, value: str) -> int:
    try:
        return int(value)
    except ValueError as exc:
        raise RowError(path, row_number, f"line number is not an integer: {value!r}") from exc
