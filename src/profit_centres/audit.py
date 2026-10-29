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


def verify_checksums(manifest: Path) -> list[str]:
    """Check a `sha256sum`-style manifest against the files beside it. Returns the problems.

    The files' bytes are compared exactly, line endings included: that is what
    the hashes cover. Only the manifest's own line endings are tolerated.
    """
    problems = []
    entries = [line.split(None, 1) for line in manifest.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
    if not entries:
        return [f"{manifest.name}: no entries"]
    for parts in entries:
        if len(parts) != 2:
            problems.append(f"{manifest.name}: malformed line {' '.join(parts)!r}")
            continue
        expected, name = parts[0].lower(), parts[1].lstrip("*").strip()
        target = manifest.parent / name
        if not target.is_file():
            problems.append(f"{name}: missing")
        elif sha256_file(target) != expected:
            problems.append(f"{name}: checksum does not match (check line endings: see .gitattributes)")
    return problems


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
