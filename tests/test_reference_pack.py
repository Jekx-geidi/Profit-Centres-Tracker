"""Reference-pack integrity on any platform. The pack itself is never modified."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest

from profit_centres.__main__ import main
from profit_centres.audit import verify_checksums

ROOT = Path(__file__).parents[1]
PACK = Path("docs/Profit_Centres_AI_Reference_Pack")
MANIFEST = ROOT / PACK / "FILE_MANIFEST_SHA256.txt"


def manifest_entries() -> dict[str, str]:
    lines = MANIFEST.read_text(encoding="utf-8").splitlines()
    return {name.strip(): digest for digest, name in (line.split(None, 1) for line in lines if line.strip())}


def git(*args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True).stdout


def test_working_copy_matches_the_manifest():
    assert verify_checksums(MANIFEST) == []


def test_cli_verifies_the_pack(capsys):
    assert main(["verify-reference-pack", "--manifest", str(MANIFEST)]) == 0
    assert "reference pack OK" in capsys.readouterr().out


@pytest.mark.parametrize("name", sorted(manifest_entries()))
def test_a_fresh_checkout_on_any_platform_reproduces_the_hashed_bytes(name):
    """Stored blob + the .gitattributes eol rule = the bytes a clone writes, whatever core.autocrlf is."""
    path = (PACK / name).as_posix()
    eol = git("check-attr", "eol", "--", path).decode().strip().rsplit(": ", 1)[-1]
    assert eol in ("lf", "crlf"), f"{path} has no eol rule, so checkout depends on core.autocrlf"
    blob = git("cat-file", "blob", f"HEAD:{path}")
    assert b"\r\n" not in blob  # stored normalised
    checked_out = blob.replace(b"\n", b"\r\n") if eol == "crlf" else blob
    assert hashlib.sha256(checked_out).hexdigest() == manifest_entries()[name]


def test_line_ending_change_is_detected(tmp_path):
    copy = tmp_path / "pack"
    shutil.copytree(ROOT / PACK, copy)
    target = copy / "GAP_ANALYSIS.md"
    target.write_bytes(target.read_bytes().replace(b"\n", b"\r\n"))
    problems = verify_checksums(copy / MANIFEST.name)
    assert problems == ["GAP_ANALYSIS.md: checksum does not match (check line endings: see .gitattributes)"]


def test_crlf_manifest_is_still_read(tmp_path):
    copy = tmp_path / "pack"
    shutil.copytree(ROOT / PACK, copy)
    manifest = copy / MANIFEST.name
    manifest.write_bytes(manifest.read_bytes().replace(b"\n", b"\r\n"))
    assert verify_checksums(manifest) == []


def test_missing_and_malformed_entries(tmp_path):
    manifest = tmp_path / "m.txt"
    manifest.write_text("abc\n" + "0" * 64 + "  absent.md\n", encoding="utf-8")
    assert verify_checksums(manifest) == ["m.txt: malformed line 'abc'", "absent.md: missing"]
    empty = tmp_path / "empty.txt"
    empty.write_text("\n", encoding="utf-8")
    assert verify_checksums(empty) == ["empty.txt: no entries"]


def test_missing_manifest_exits_2(tmp_path):
    assert main(["verify-reference-pack", "--manifest", str(tmp_path / "nope.txt")]) == 2
