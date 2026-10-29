"""CSV and value parsing shared by loaders and registers."""

from __future__ import annotations

import csv
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable, Sequence


class RowError(ValueError):
    """A single row failed to parse. Carries the file and line for the report."""

    def __init__(self, path: Path, row_number: int, message: str):
        super().__init__(f"{path.name}:{row_number}: {message}")
        self.path = path
        self.row_number = row_number


def read_rows(path: Path, required: Sequence[str]) -> list[tuple[int, dict[str, str]]]:
    """Return (file line number, row) pairs. Raises if a required column is missing."""
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in required if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path.name}: missing columns {', '.join(missing)}")
        return [(i + 2, {k: (v or "").strip() for k, v in row.items() if k}) for i, row in enumerate(reader)]


def write_rows(path: Path, columns: Sequence[str], rows: Iterable[Sequence[object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(columns)
        for row in rows:
            writer.writerow(["" if v is None else str(v) for v in row])


def parse_date(value: str) -> date:
    return date.fromisoformat(value)


def parse_optional_date(value: str) -> date | None:
    return date.fromisoformat(value) if value else None


PERIOD = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def parse_period(value: str) -> str:
    """A month as YYYY-MM. Rejects 2026-1, 2026-13 and full dates."""
    if not PERIOD.match(value):
        raise ValueError(f"period must be YYYY-MM, got {value!r}")
    return value


def parse_decimal(value: str) -> Decimal:
    try:
        return Decimal(value.replace(",", ""))
    except InvalidOperation as exc:
        raise ValueError(f"not a number: {value!r}") from exc
