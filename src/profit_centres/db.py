"""SQL migrations for the profit_centres schema (db/migrations, docs/DATABASE.md).

Lists and applies migration files over a connection the caller opens. There is
deliberately no CLI command: applying to a shared database is a reviewed,
manual step (docs/DATABASE.md §7). The offline CSV pipeline does not use this.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "db" / "migrations"
SYNTHETIC_SEED = ROOT / "db" / "seed" / "synthetic_seed.sql"
NAME = re.compile(r"^(\d{4})_[a-z0-9_]+\.sql$")


def migration_files(directory: Path = MIGRATIONS) -> list[Path]:
    """Migrations in order. Raises if a name is malformed or the numbering has a gap."""
    files = sorted(directory.glob("*.sql"))
    for expected, path in enumerate(files, start=1):
        match = NAME.match(path.name)
        if not match:
            raise ValueError(f"{path.name}: migration names are NNNN_lower_snake.sql")
        if int(match.group(1)) != expected:
            raise ValueError(f"{path.name}: expected migration {expected:04d}; numbering must have no gaps")
    return files


def apply(conn, files: list[Path]) -> list[str]:
    """Run each file as written (each manages its own transaction). The connection must be in autocommit."""
    applied = []
    for path in files:
        conn.execute(path.read_text(encoding="utf-8"))
        applied.append(path.name)
    return applied
