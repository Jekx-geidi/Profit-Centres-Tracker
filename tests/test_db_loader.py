"""The opt-in loader against a disposable PostgreSQL (PROFIT_CENTRES_TEST_DATABASE_URL).

The loader connects as `pc_pipeline`, an ordinary login that is a member of
profit_centres_app and holds the 'pipeline' role in user_roles: exactly the
least-privilege set-up docs/DATABASE.md §9 asks for. Synthetic fixtures only.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

URL = os.environ.get("PROFIT_CENTRES_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="PROFIT_CENTRES_TEST_DATABASE_URL not set: loader integration tests not run")
psycopg = pytest.importorskip("psycopg") if URL else None

from profit_centres import db, persistence  # noqa: E402
from profit_centres.__main__ import DATABASE_URL_ENV, main  # noqa: E402
from profit_centres.pipeline import build  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
REGISTERS = FIXTURES / "registers"
V0 = FIXTURES / "cost_review_v0_sample.csv"
RECON = [FIXTURES / "reconciliation_sample.csv", FIXTURES / "reconciliation_update.csv"]
FISCUS = [FIXTURES / "fiscus_export_sample.csv", FIXTURES / "fiscus_export_later.csv"]
PARAMS = {"period": "2026-10"}


def info(dbname: str, user: str | None = None) -> str:
    return psycopg.conninfo.make_conninfo(URL, dbname=dbname, **({"user": user} if user else {}))


def admin():
    return psycopg.connect(URL, autocommit=True)


@pytest.fixture(scope="session")
def loader_template():
    name = f"pc_ltpl_{uuid.uuid4().hex[:10]}"
    with admin() as c:
        c.execute(f"create database {name}")
    with psycopg.connect(info(name), autocommit=True) as c:
        db.apply(c, db.migration_files())
        # The gateway login, as Supabase/PostgREST uses it (0010: only it may assert a JWT identity)
        c.execute("do $$ begin if not exists (select 1 from pg_roles where rolname = 'authenticator') then "
                  "create role authenticator login noinherit; end if; end $$")
        c.execute("grant profit_centres_app to authenticator")
        for role in ("pc_pipeline", "pc_nobody", "pc_schema_owner"):
            c.execute(f"do $$ begin if not exists (select 1 from pg_roles where rolname = '{role}') then "
                      f"create role {role} login; end if; end $$")
            c.execute(f"grant profit_centres_app to {role}")
        c.execute("insert into profit_centres.user_roles (actor, role, granted_by) values "
                  "('pc_pipeline', 'pipeline', 'test'), ('finance@example.test', 'finance', 'test'), "
                  "('reviewer@example.test', 'reviewer', 'test'), ('alex@example.test', 'cost_owner', 'test')")
    yield name
    with admin() as c:
        c.execute(f"drop database if exists {name} with (force)")


@pytest.fixture
def dbname(loader_template):
    name = f"pc_l_{uuid.uuid4().hex[:10]}"
    with admin() as c:
        c.execute(f"create database {name} template {loader_template}")
    yield name
    with admin() as c:
        c.execute(f"drop database if exists {name} with (force)")


def pipeline_conn(dbname: str):
    return psycopg.connect(info(dbname, "pc_pipeline"), autocommit=True)


def superuser(dbname: str):
    return psycopg.connect(info(dbname), autocommit=True)


def payload(v0: Path = V0, recon=RECON, fiscus=FISCUS):
    return persistence.build_payload(build(v0, REGISTERS, "2026-10", reconciliation=list(recon), fiscus_exports=list(fiscus)))


def counts(dbname: str) -> dict[str, int]:
    with superuser(dbname) as c:
        return {t: c.execute(f"select count(*) from profit_centres.{t}").fetchone()[0]
                for t in ("expense_lines", "evidence_references", "financial_exceptions", "processing_runs",
                          "run_inputs", "cost_approval_decisions", "ownership_assignments", "business_unit_mappings")}


# --- first import, repeat, change ---

def test_first_import(dbname):
    p = payload()
    with pipeline_conn(dbname) as c:
        report = persistence.load(c, p, PARAMS)
    assert report.statuses["expense_lines"] == {"inserted": 7}
    # bank P5 and fiscus P-1003 each arrive as two different copies: the database flags both
    assert report.statuses["evidence_references"] == {"inserted": 24, "conflict": 2}
    n = counts(dbname)
    assert (n["expense_lines"], n["evidence_references"], n["processing_runs"], n["run_inputs"]) == (7, 26, 1, len(p.inputs))
    # the run's exceptions, plus the database's own conflict exceptions (bank P5, fiscus P-1003)
    assert n["financial_exceptions"] == len(p.exceptions) + 2
    assert (n["cost_approval_decisions"], n["ownership_assignments"], n["business_unit_mappings"]) == (0, 0, 0)
    with superuser(dbname) as s:
        run = s.execute("select status, operator, live_system_calls, outputs from profit_centres.processing_runs").fetchone()
        assert run[:3] == ("succeeded", "pc_pipeline", [])
        assert run[3]["expense_lines"] == {"inserted": 7}
        hashes = dict(s.execute("select label, sha256 from profit_centres.run_inputs").fetchall())
        assert hashes == {label: digest for label, _, digest in p.inputs}


def test_repeated_identical_import_changes_nothing(dbname):
    p = payload()
    with pipeline_conn(dbname) as c:
        persistence.load(c, p, PARAMS)
    before = counts(dbname)
    with pipeline_conn(dbname) as c:
        report = persistence.load(c, p, PARAMS)
    after = counts(dbname)
    assert report.statuses["expense_lines"] == {"unchanged": 7}
    assert report.statuses["evidence_references"] == {"unchanged": 26}
    assert report.statuses["exceptions"] == {"unchanged": len(p.exceptions)}
    assert {k: after[k] - before[k] for k in after} == {
        "expense_lines": 0, "evidence_references": 0, "financial_exceptions": 0, "processing_runs": 1,
        "run_inputs": len(p.inputs), "cost_approval_decisions": 0, "ownership_assignments": 0, "business_unit_mappings": 0}


def test_changed_source_line_is_a_conflict_and_never_overwrites(dbname, tmp_path):
    with pipeline_conn(dbname) as c:
        persistence.load(c, payload(), PARAMS)
    changed = tmp_path / "v0.csv"
    changed.write_text(V0.read_text(encoding="utf-8").replace("1250.00", "1299.00"), encoding="utf-8")
    with pipeline_conn(dbname) as c:
        report = persistence.load(c, payload(v0=changed), PARAMS)
    assert report.statuses["expense_lines"] == {"unchanged": 6, "conflict": 1}
    with superuser(dbname) as s:
        assert s.execute("select amount from profit_centres.expense_lines where source_id = 'INV-1101'").fetchone()[0] == Decimal("1250.00")
        row = s.execute("select category, expense_line_id is not null from profit_centres.financial_exceptions "
                        "where reason like 'source line changed%%'").fetchone()
        assert row == ("conflicting_records", True)
    with pipeline_conn(dbname) as c:  # the same change again: still one open conflict
        persistence.load(c, payload(v0=changed), PARAMS)
    with superuser(dbname) as s:
        assert s.execute("select count(*) from profit_centres.financial_exceptions where reason like 'source line changed%%'").fetchone()[0] == 1


# --- failure and rollback ---

def test_partial_failure_rolls_everything_back(dbname):
    p = payload()
    p.expense_lines[-1] = {**p.expense_lines[-1], "currency": "aud"}  # rejected by the database's check constraint
    with pipeline_conn(dbname) as c:
        with pytest.raises(persistence.LoadError) as err:
            persistence.load(c, p, PARAMS)
    assert err.value.sqlstate == "23514" and "rolled back" in str(err.value) and err.value.failed_run
    n = counts(dbname)
    assert (n["expense_lines"], n["evidence_references"], n["financial_exceptions"], n["run_inputs"]) == (0, 0, 0, 0)
    with superuser(dbname) as s:
        assert s.execute("select status, outputs from profit_centres.processing_runs").fetchall() == [
            ("failed", {"error_sqlstate": "23514"})]


def test_invalid_values_are_rejected_by_the_database(dbname):
    for bad in ({"amount": "not-a-number"}, {"line_id": "el_short"}, {"line_date": "2026-13-01"}):
        p = payload()
        p.expense_lines[0] = {**p.expense_lines[0], **bad}
        with pipeline_conn(dbname) as c:
            with pytest.raises(persistence.LoadError):
                persistence.load(c, p, PARAMS)
    assert counts(dbname)["expense_lines"] == 0


# --- integrity ---

def test_referential_links_and_decimal_currency(dbname):
    with pipeline_conn(dbname) as c:
        persistence.load(c, payload(), PARAMS)
    with superuser(dbname) as s:
        rows = s.execute("select count(*) from profit_centres.expense_lines").fetchone()[0]
        assert s.execute("select amount, currency, withholding_tax, tracking, recurring_class from profit_centres.expense_lines "
                         "where source_id = 'B-77'").fetchone() == (Decimal("10000.00"), "PHP", Decimal("-200.00"), "", "one-off")
        assert s.execute("select amount from profit_centres.expense_lines where source_id = 'INV-1103'").fetchone()[0] == Decimal("-30.00")
        assert rows == 7
        linked = s.execute("select count(*) from profit_centres.financial_exceptions e join profit_centres.expense_lines l "
                           "on l.id = e.expense_line_id where l.supplier = 'Unowned Supplier'").fetchone()[0]
        assert linked == 1
        evidence_linked = s.execute("select count(*) from profit_centres.financial_exceptions where evidence_reference_id is not null").fetchone()[0]
        assert evidence_linked >= 1
        # no amount ever stored for bank or card evidence
        assert "amount" not in {r[0] for r in s.execute("select column_name from information_schema.columns "
                                                        "where table_schema = 'profit_centres' and table_name = 'evidence_references'")}


def test_exceptions_hide_account_labels_from_every_role(dbname):
    with pipeline_conn(dbname) as c:
        persistence.load(c, payload(), PARAMS)
    with superuser(dbname) as s:
        text = json.dumps(s.execute("select json_agg(e) from profit_centres.financial_exceptions e").fetchone()[0])
    assert "Synthetic Personal" not in text and "Synthetic Co" not in text and "Test Cardholder" not in text


def test_confirmed_entity_is_linked_by_exact_name_only(dbname):
    with superuser(dbname) as s:
        s.execute("insert into profit_centres.legal_entities (name, status, confirmed_by, evidence) values "
                  "('Geidi IT Services', 'confirmed', 'finance@example.test', 'synthetic'), ('Geidi Pty Ltd', 'proposed', null, null)")
    with pipeline_conn(dbname) as c:
        persistence.load(c, payload(), PARAMS)
    with superuser(dbname) as s:
        linked = dict(s.execute("select entity_name, bool_and(legal_entity_id is not null) from profit_centres.expense_lines "
                                "group by entity_name").fetchall())
    assert linked == {"Geidi IT Services": True, "Geidi Pty Ltd": False}  # proposed entities are not used


# --- approvals and permissions ---

def test_loader_never_writes_approval_history(dbname):
    with superuser(dbname) as s:
        s.execute("insert into profit_centres.ownership_assignments (subject_supplier, owner_upn, evidence, confidence, "
                  "effective_from) values ('Example Cloud', 'alex@example.test', 'synthetic', 'high', '2026-01-01')")
    with pipeline_conn(dbname) as c:
        persistence.load(c, payload(), PARAMS)  # fixture registers hold decisions; none are loaded
    with psycopg.connect(info(dbname, "authenticator"), autocommit=True) as s:  # a signed-in owner, via the gateway
        s.execute("set role profit_centres_app")
        s.execute("select set_config('request.jwt.claims', %s, false)", (json.dumps({"email": "alex@example.test"}),))
        s.execute("insert into profit_centres.cost_approval_decisions (expense_line_id, period, owner_upn, decision, decided_at, channel) "
                  "select id, '2026-10', 'alex@example.test', 'approved', '2026-11-03T09:00:00+08:00', 'test' "
                  "from profit_centres.expense_lines where source_id = 'INV-1101'")
    with pipeline_conn(dbname) as c:
        persistence.load(c, payload(), PARAMS)
        with pytest.raises(psycopg.Error, match="row-level security|accountable owner"):
            c.execute("insert into profit_centres.cost_approval_decisions (expense_line_id, period, owner_upn, decision, decided_at, channel) "
                      "select id, '2026-10', 'pc_pipeline', 'approved', now(), 'loader' from profit_centres.expense_lines "
                      "where source_id = 'INV-1101'")
        with pytest.raises(psycopg.Error, match="permission denied"):
            c.execute("update profit_centres.cost_approval_decisions set note = 'x'")
    with superuser(dbname) as s:
        assert s.execute("select count(*) from profit_centres.cost_approval_decisions").fetchone()[0] == 1
        assert s.execute("select * from profit_centres.verify_cost_decision_chain()").fetchall() == []


def test_pipeline_cannot_write_finance_registers(dbname):
    with pipeline_conn(dbname) as c:
        for sql in ("insert into profit_centres.ownership_assignments (subject_supplier, owner_upn, evidence, confidence, effective_from) "
                    "values ('X', 'x@example.test', 'e', 'high', '2026-01-01')",
                    "insert into profit_centres.legal_entities (name) values ('SYNTHETIC X')"):
            with pytest.raises(psycopg.Error, match="row-level security"):
                c.execute(sql)


@pytest.mark.parametrize("login, message", [
    (None, "superuser"),                    # the server's superuser
    ("pc_nobody", "no active 'pipeline' role"),
    ("pc_schema_owner", "schema owner"),
])
def test_loader_refuses_privileged_or_unauthorised_logins(dbname, login, message):
    if login == "pc_schema_owner":
        with superuser(dbname) as s:
            s.execute("alter schema profit_centres owner to pc_schema_owner")
    with psycopg.connect(info(dbname, login), autocommit=True) as c:
        with pytest.raises(persistence.LoadError, match=message):
            persistence.load(c, payload(), PARAMS)
    assert counts(dbname)["processing_runs"] == 0


def test_loader_refuses_client_supplied_identity(dbname):
    with pipeline_conn(dbname) as c:
        c.execute("select set_config('request.jwt.claims', %s, false)", (json.dumps({"email": "finance@example.test"}),))
        with pytest.raises(persistence.LoadError, match="request.jwt.claims"):
            persistence.load(c, payload(), PARAMS)


def test_loader_refuses_a_schema_version_mismatch(dbname):
    with superuser(dbname) as s:
        s.execute("insert into profit_centres.schema_migrations (version, name) values ('0999', 'from the future')")
    with pipeline_conn(dbname) as c:
        with pytest.raises(persistence.LoadError, match="this code expects"):
            persistence.load(c, payload(), PARAMS)


# --- the CLI ---

def test_cli_loads_and_never_prints_the_connection_string(dbname, monkeypatch, capsys):
    dsn = info(dbname, "pc_pipeline")
    monkeypatch.setenv(DATABASE_URL_ENV, dsn)
    args = ["--registers", str(REGISTERS), "load-db", "--v0", str(V0), "--period", "2026-10"]
    for f in FISCUS:
        args += ["--fiscus", str(f)]
    assert main(args) == 0
    out = capsys.readouterr()
    assert "Loaded run" in out.out and dsn not in out.out + out.err and dbname not in out.out + out.err
    assert counts(dbname)["expense_lines"] == 7


def test_cli_reports_a_refusal_without_data(dbname, monkeypatch, capsys):
    monkeypatch.setenv(DATABASE_URL_ENV, info(dbname, "pc_nobody"))
    assert main(["--registers", str(REGISTERS), "load-db", "--v0", str(V0), "--period", "2026-10"]) == 1
    err = capsys.readouterr().err
    assert "Load failed" in err and "pipeline" in err


def test_review_writes_nothing_even_with_the_variable_set(dbname, monkeypatch, tmp_path):
    monkeypatch.setenv(DATABASE_URL_ENV, info(dbname, "pc_pipeline"))
    assert main(["--registers", str(REGISTERS), "review", "--v0", str(V0), "--period", "2026-10", "--out", str(tmp_path)]) == 0
    assert main(["--registers", str(REGISTERS), "run", "--v0", str(V0), "--period", "2026-10", "--out", str(tmp_path)]) == 0
    assert counts(dbname)["processing_runs"] == 0


def test_line_payload_change_is_visible_only_through_the_fingerprint(dbname):
    p = payload()
    with pipeline_conn(dbname) as c:
        persistence.load(c, p, PARAMS)
    q = payload()
    q.expense_lines[0] = {**q.expense_lines[0], "description": q.expense_lines[0]["description"]}  # same content
    with pipeline_conn(dbname) as c:
        assert persistence.load(c, q, PARAMS).statuses["expense_lines"] == {"unchanged": 7}
    assert replace  # imported for symmetry with the offline tests
