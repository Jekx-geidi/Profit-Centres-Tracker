"""Loader payload and opt-in behaviour. No database needed; runs everywhere."""

from __future__ import annotations

import json
import sys
import types
from dataclasses import replace
from pathlib import Path

import pytest

from profit_centres import persistence
from profit_centres.__main__ import DATABASE_URL_ENV, main
from profit_centres.pipeline import build

FIXTURES = Path(__file__).parent / "fixtures"
REGISTERS = FIXTURES / "registers"
V0 = FIXTURES / "cost_review_v0_sample.csv"
RECON = [FIXTURES / "reconciliation_sample.csv", FIXTURES / "reconciliation_update.csv"]
FISCUS = [FIXTURES / "fiscus_export_sample.csv", FIXTURES / "fiscus_export_later.csv"]
PERSONAL = "Synthetic Personal – AUD"


@pytest.fixture(scope="module")
def pipeline():
    return build(V0, REGISTERS, "2026-10", reconciliation=RECON, fiscus_exports=FISCUS)


@pytest.fixture(scope="module")
def payload(pipeline):
    return persistence.build_payload(pipeline)


def test_payload_is_deterministic(pipeline):
    a, b = persistence.build_payload(pipeline), persistence.build_payload(pipeline)
    assert json.dumps(a.__dict__, sort_keys=True, default=str) == json.dumps(b.__dict__, sort_keys=True, default=str)


def test_expense_lines_keep_decimal_text_currency_and_original_coding(payload):
    lines = {l["line_id"]: l for l in payload.expense_lines}
    assert len(lines) == 7
    contractor = next(l for l in lines.values() if l["source_id"] == "B-77")
    assert (contractor["amount"], contractor["currency"], contractor["withholding_tax"]) == ("10000.00", "PHP", "-200.00")
    credit = next(l for l in lines.values() if l["source_id"] == "INV-1103")
    assert credit["amount"] == "-30.00"
    assert {l["recurring_class"] for l in lines.values()} >= {"recurring", "one-off"}
    assert all(len(l["fingerprint"]) == 64 for l in lines.values())


def test_line_fingerprint_changes_with_any_field(pipeline):
    line = pipeline.lines[0]
    base = persistence.line_fingerprint(line)
    assert persistence.line_fingerprint(replace(line)) == base
    for change in ({"amount": line.amount + 1}, {"tracking": "X"}, {"supplier": line.supplier + " "}, {"currency": "NZD"}):
        assert persistence.line_fingerprint(replace(line, **change)) != base, change


def test_card_evidence_has_no_amount_payee_or_cardholder(payload):
    assert payload.evidence
    for ref in payload.evidence:
        assert set(ref) == {"source_system", "account_ref", "source_key", "source_version", "evidence_kind",
                            "occurred_on", "fingerprint"}
    text = json.dumps(payload.__dict__, default=str)
    assert "Test Cardholder" not in text


def test_fiscus_fingerprint_ignores_the_cardholder_but_not_the_content(pipeline):
    t = pipeline.card.current[0]
    assert persistence.fiscus_fingerprint(replace(t, made_by_present=not t.made_by_present)) == persistence.fiscus_fingerprint(t)
    assert persistence.fiscus_fingerprint(replace(t, amount=t.amount + 1)) != persistence.fiscus_fingerprint(t)


def test_evidence_kinds_and_wise_reference_not_assumed_unique(payload):
    kinds = {(r["source_system"], r["evidence_kind"]) for r in payload.evidence}
    assert kinds == {("synthetic-recon", "bank_line"), ("fiscus", "card_payment"), ("fiscus", "card_fee")}
    p1001 = [r for r in payload.evidence if r["source_key"] == "P-1001" and r["source_system"] == "fiscus"]
    assert len({r["account_ref"] for r in p1001}) == 2


def test_account_labels_never_reach_exception_rows(payload):
    text = json.dumps(payload.exceptions)
    assert PERSONAL not in text and "Synthetic Co – AUD" not in text
    entity = next(x for x in payload.exceptions if x["category"] == "legal_entity")
    assert entity["subject"].startswith("Fiscus balance account:")
    assert all(not r.startswith("fiscus:") and not r.startswith("synthetic-recon:") for x in payload.exceptions for r in x["refs"])


def test_evidence_conflicts_are_left_to_the_database(pipeline, payload):
    python_conflicts = [x for x in pipeline.exceptions if x.category.value == "conflicting_records"]
    assert len(python_conflicts) == 2 and payload.skipped_exceptions == 2
    assert not any(x["category"] == "conflicting_records" for x in payload.exceptions)


def test_exceptions_link_one_line_and_keep_non_period_sources(payload):
    unowned = next(x for x in payload.exceptions if x["subject"] == "Unowned Supplier @ Geidi Pty Ltd")
    assert unowned["expense_line"] == "el_5dc63764930b24ec" and unowned["period"] == "2026-10"
    orphan_tax = next(x for x in payload.exceptions if "withholding tax" in x["reason"])
    assert orphan_tax["period"] is None and "source:cost_review_v0_sample.csv:8" in orphan_tax["refs"]


def test_no_approval_decisions_rules_or_ownership_in_the_payload(payload):
    assert set(payload.__dict__) == {"period", "expense_lines", "evidence", "exceptions", "inputs", "skipped_exceptions"}


# --- opt-in only ---

@pytest.fixture
def no_database(monkeypatch):
    """A psycopg stand-in that fails the test if anything tries to connect."""
    calls = []
    fake = types.ModuleType("psycopg")

    def connect(*args, **kwargs):
        calls.append(1)
        raise AssertionError("a database connection was attempted")
    fake.connect = connect
    fake.OperationalError = type("OperationalError", (Exception,), {})
    fake.Error = Exception
    monkeypatch.setitem(sys.modules, "psycopg", fake)
    monkeypatch.setenv(DATABASE_URL_ENV, "postgresql://must-not-be-used@invalid/none")
    return calls


@pytest.mark.parametrize("command", ["run", "review"])
def test_run_and_review_never_touch_a_database(no_database, tmp_path, command):
    args = ["--registers", str(REGISTERS), command, "--v0", str(V0), "--period", "2026-10", "--out", str(tmp_path)]
    for path in RECON:
        args += ["--reconciliation", str(path)]
    assert main(args) == 0
    assert no_database == []


def test_dry_run_connects_to_nothing(no_database, capsys):
    assert main(["--registers", str(REGISTERS), "load-db", "--v0", str(V0), "--period", "2026-10", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert '"expense_lines": 7' in out and "no database was contacted" in out
    assert no_database == []


def test_load_db_needs_the_environment_variable(monkeypatch, capsys):
    monkeypatch.delenv(DATABASE_URL_ENV, raising=False)
    assert main(["--registers", str(REGISTERS), "load-db", "--v0", str(V0), "--period", "2026-10"]) == 2
    assert "is not set" in capsys.readouterr().err


def test_invalid_input_is_rejected_before_any_connection(no_database, tmp_path):
    bad = tmp_path / "v0.csv"
    bad.write_text(V0.read_text(encoding="utf-8").replace("1250.00", "abc"), encoding="utf-8")
    with pytest.raises(Exception, match="not a number"):
        main(["--registers", str(REGISTERS), "load-db", "--v0", str(bad), "--period", "2026-10"])
    assert main(["--registers", str(REGISTERS), "load-db", "--v0", str(V0), "--period", "2026-13"]) == 2
    assert no_database == []


def test_connection_string_is_never_printed(monkeypatch, capsys):
    fake = types.ModuleType("psycopg")

    class OperationalError(Exception):
        pass

    def connect(*args, **kwargs):
        raise OperationalError("could not connect to server at secret-host with password hunter2")
    fake.connect, fake.OperationalError, fake.Error = connect, OperationalError, Exception
    monkeypatch.setitem(sys.modules, "psycopg", fake)
    monkeypatch.setenv(DATABASE_URL_ENV, "postgresql://loader:hunter2@secret-host/db")
    assert main(["--registers", str(REGISTERS), "load-db", "--v0", str(V0), "--period", "2026-10"]) == 2
    captured = capsys.readouterr()
    assert "hunter2" not in captured.out + captured.err and "secret-host" not in captured.out + captured.err


# --- review-db is opt-in too ---

def test_csv_commands_ignore_the_reporting_variable(no_database, monkeypatch, tmp_path):
    from profit_centres.__main__ import REPORTING_URL_ENV
    monkeypatch.setenv(REPORTING_URL_ENV, "postgresql://must-not-be-used@invalid/none")
    for command in ("run", "review"):
        assert main(["--registers", str(REGISTERS), command, "--v0", str(V0), "--period", "2026-10", "--out", str(tmp_path)]) == 0
    assert main(["--registers", str(REGISTERS), "load-db", "--v0", str(V0), "--period", "2026-10", "--dry-run"]) == 0
    assert no_database == []


def test_review_db_checks_month_and_variable_before_reading(no_database, monkeypatch, capsys):
    from profit_centres.__main__ import REPORTING_URL_ENV
    assert main(["review-db", "--month", "2026-13"]) == 2
    monkeypatch.delenv(REPORTING_URL_ENV, raising=False)
    assert main(["review-db", "--month", "2026-10"]) == 2
    assert "is not set" in capsys.readouterr().err
    assert no_database == []


def test_review_db_never_prints_the_connection_string(monkeypatch, capsys):
    from profit_centres.__main__ import REPORTING_URL_ENV
    fake = types.ModuleType("psycopg")

    class OperationalError(Exception):
        pass

    def connect(*args, **kwargs):
        raise OperationalError("could not connect to reader-host with password s3cret")
    fake.connect, fake.OperationalError, fake.Error = connect, OperationalError, Exception
    monkeypatch.setitem(sys.modules, "psycopg", fake)
    monkeypatch.setenv(REPORTING_URL_ENV, "postgresql://reader:s3cret@reader-host/db")
    assert main(["review-db", "--month", "2026-10"]) == 2
    captured = capsys.readouterr()
    assert "s3cret" not in captured.out + captured.err and "reader-host" not in captured.out + captured.err
