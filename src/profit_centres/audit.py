"""Run manifest: what each run read, what it wrote, who ran it (plan 5.3)."""

from __future__ import annotations

import getpass
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from profit_centres import __version__


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def write_manifest(path: Path, inputs: dict[str, Path], outputs: list[Path], parameters: dict[str, str]) -> None:
    manifest = {
        "tool": "profit-centres",
        "version": __version__,
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "operator": os.environ.get("PROFIT_CENTRES_OPERATOR") or getpass.getuser(),
        "parameters": parameters,
        "live_system_calls": [],
        "inputs": {label: {"path": p.as_posix(), "sha256": sha256_file(p)} for label, p in sorted(inputs.items())},
        "outputs": {p.name: sha256_file(p) for p in sorted(outputs)},
    }
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
