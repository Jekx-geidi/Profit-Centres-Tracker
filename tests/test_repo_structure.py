"""Repository structure and data-handling guards. Run in CI on a clean checkout."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from profit_centres import approvals, card_spend, decisions, mappings, owners, revenue

ROOT = Path(__file__).parents[1]

REQUIRED = (
    "README.md", "HANDOVER.md", "pyproject.toml", "geidi.yaml", ".env.example", ".gitignore", ".gitattributes",
    ".gitlab-ci.yml", "docs/DATA_CONTRACT.md", "docs/RECONCILIATION_INTEGRATION.md", "docs/WTW_FISCUS_INTEGRATION.md", "docs/DATABASE.md", "docs/AUTH.md",
    "docs/AUTH_DECISIONS.md", "docs/AUTH_DEV_RUNBOOK.md", "db/rollback/0012_identity_links.sql",
    "db/migrations/0001_foundation.sql", "db/seed/synthetic_seed.sql",
    "docs/PHASE_1_6A.md", "docs/UNIFIED_FINANCE_UI.md", "docs/FISCUS_INTEGRATION_BOUNDARIES.md",
    "prototype/index.html", "prototype/data/synthetic.json", "prototype/tools/build_data.py",
    "docs/Profit_Centres_AI_Reference_Pack/FILE_MANIFEST_SHA256.txt",
    "registers/owners.csv", "registers/approval_rules.csv", "registers/revenue_links.csv",
    "registers/business_unit_mappings.csv", "registers/fiscus_balance_entities.csv",
    "registers/approvals/.gitkeep", "outputs/.gitkeep", "src/profit_centres/__init__.py",
)

REGISTER_HEADERS = {
    "registers/owners.csv": owners.COLUMNS,
    "registers/approval_rules.csv": approvals.COLUMNS,
    "registers/revenue_links.csv": revenue.COLUMNS,
    "registers/business_unit_mappings.csv": mappings.COLUMNS,
    "registers/fiscus_balance_entities.csv": card_spend.ENTITY_COLUMNS,
}


def tracked(prefix: str) -> list[str]:
    out = subprocess.run(["git", "ls-files", "--", prefix], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    return [line for line in out.splitlines() if line]


@pytest.mark.parametrize("path", REQUIRED)
def test_required_file_exists(path):
    assert (ROOT / path).is_file(), path


@pytest.mark.parametrize("path, columns", sorted(REGISTER_HEADERS.items()))
def test_register_header_matches_the_code(path, columns):
    first = (ROOT / path).read_text(encoding="utf-8-sig").splitlines()[0]
    assert first.split(",") == list(columns)


def test_decision_register_header_is_documented():
    assert "| period | yes |" in (ROOT / "docs/DATA_CONTRACT.md").read_text(encoding="utf-8")
    assert decisions.COLUMNS[0] == "period"


def test_no_generated_output_or_real_decision_is_tracked():
    assert tracked("outputs") == ["outputs/.gitkeep"]
    assert tracked("registers/approvals") == ["registers/approvals/.gitkeep"]


def test_no_env_file_is_tracked_and_the_example_has_no_values():
    assert not [p for p in tracked(".") if Path(p).name == ".env"]
    for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            name, _, value = line.partition("=")
            assert value == "", f"{name} has a value in .env.example"


def test_ci_has_no_deploy_stage_or_secrets():
    ci = (ROOT / ".gitlab-ci.yml").read_text(encoding="utf-8").lower()
    assert "deploy" not in ci.replace("no deploy stage", "")
    for word in ("password", "token:", "secret:", "api_key"):
        assert word not in ci
