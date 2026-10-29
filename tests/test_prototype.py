"""The Phase 1.6A prototype: its synthetic data and its browser tests.

The prototype's numbers must come from the Python engine (tools/build_data.py), must be
synthetic, and its own Node test suite must pass. No network or database is used.
"""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
PROTO = ROOT / "prototype"
COMMITTED = PROTO / "data" / "synthetic.json"


def _builder():
    spec = importlib.util.spec_from_file_location("build_data", PROTO / "tools" / "build_data.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_committed_data_is_exactly_what_the_engine_produces(tmp_path):
    builder = _builder()
    fresh = builder.render(builder.build_dataset(tmp_path / "source"))
    assert fresh == COMMITTED.read_text(encoding="utf-8"), "run: python prototype/tools/build_data.py"


def test_committed_sources_match_the_generator(tmp_path):
    _builder().write_sources(tmp_path / "source")
    for path in sorted((tmp_path / "source").rglob("*.csv")):
        committed = PROTO / "data" / "source" / path.relative_to(tmp_path / "source")
        assert committed.read_bytes() == path.read_bytes(), committed


def test_data_is_synthetic_only():
    data = json.loads(COMMITTED.read_text(encoding="utf-8"))
    assert data["meta"]["synthetic"] is True
    text = COMMITTED.read_text(encoding="utf-8") + "".join(p.read_text(encoding="utf-8-sig") for p in (PROTO / "data").rglob("*.csv"))
    emails = set(re.findall(r"[\w.+-]+@[\w.-]+\.[a-z]+", text))
    assert emails and all(e.endswith("@example.test") for e in emails), emails
    assert all("Synthetic" in e for e in data["meta"]["entities"])
    for real in ("Geidi", "Paul Ryan", "Suzyn", "Angeli", "Nicko", "geidi.com"):
        assert real not in text, real
    assert all(c.startswith("CC-DEMO-") for c in {l["centre"] for l in data["lines"] if l["centre"]})


def test_engine_results_reach_the_prototype():
    data = json.loads(COMMITTED.read_text(encoding="utf-8"))
    notes = {l["rule_note"] for l in data["lines"]}
    assert {"R-102 revoked 2026-10-01", "R-103 valid 2026-07-01 to 2026-09-30 only"} <= notes
    assert {x["category"] for x in data["exceptions"]} >= {"ownership", "business_unit_mapping", "bank_matching",
                                                           "conflicting_records", "revenue_link", "legal_entity"}
    assert {c["mapping_status"] for c in data["card"]} >= {"mapped", "unknown_at_source", "proposed_not_approved", "unmapped"}
    assert any(c["state"] == "conflict" for c in data["card"])
    assert "Demo Cardholder" not in COMMITTED.read_text(encoding="utf-8")  # the cardholder never reaches the browser


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed: prototype browser tests not run")
def test_prototype_browser_tests_pass():
    result = subprocess.run(["node", "--test", "tests/domain.test.js", "tests/store.test.js", "tests/views.test.js"],
                            cwd=PROTO, capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-2000:]
    assert re.search(r"pass (\d+)", result.stdout) and "fail 0" in result.stdout
