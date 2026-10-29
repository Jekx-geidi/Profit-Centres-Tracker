"""Read-only database review (review-db) against a disposable PostgreSQL.

Viewers are real logins in profit_centres_reader, named by their UPN, so identity comes
from the login and RLS decides what each sees. Data is the synthetic fixtures loaded by
the real loader, plus Finance-style ownership, a centre, a rule and owner decisions.
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

import pytest

URL = os.environ.get("PROFIT_CENTRES_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="PROFIT_CENTRES_TEST_DATABASE_URL not set: reporting integration tests not run")
psycopg = pytest.importorskip("psycopg") if URL else None

from profit_centres import db, persistence, reporting  # noqa: E402
from profit_centres.__main__ import REPORTING_URL_ENV, main  # noqa: E402
from profit_centres.pipeline import build  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
REGISTERS = FIXTURES / "registers"
V0 = FIXTURES / "cost_review_v0_sample.csv"
RECON = [FIXTURES / "reconciliation_sample.csv", FIXTURES / "reconciliation_update.csv"]
FISCUS = [FIXTURES / "fiscus_export_sample.csv", FIXTURES / "fiscus_export_later.csv"]
READERS = ("finance@example.test", "reviewer@example.test", "alex@example.test", "sam@example.test", "stranger@example.test")
SENSITIVE = ("Synthetic Co", "Synthetic Personal", "Test Cardholder")


def info(dbname: str, user: str | None = None) -> str:
    return psycopg.conninfo.make_conninfo(URL, dbname=dbname, **({"user": user} if user else {}))


def admin():
    return psycopg.connect(URL, autocommit=True)


def as_app(dbname: str, actor: str):
    c = psycopg.connect(info(dbname, "authenticator"), autocommit=True)  # a signed-in user, via the gateway
    c.execute("set role profit_centres_app")
    c.execute("select set_config('request.jwt.claims', %s, false)", (json.dumps({"email": actor}),))
    return c


def load(dbname: str, v0: Path = V0):
    p = persistence.build_payload(build(v0, REGISTERS, "2026-10", reconciliation=RECON, fiscus_exports=FISCUS))
    with psycopg.connect(info(dbname, "pc_pipeline"), autocommit=True) as c:
        return persistence.load(c, p, {"period": "2026-10"})


@pytest.fixture(scope="session")
def empty_template():
    name = f"pc_rt0_{uuid.uuid4().hex[:10]}"
    with admin() as c:
        c.execute(f"create database {name}")
    with psycopg.connect(info(name), autocommit=True) as c:
        db.apply(c, db.migration_files())
        # The gateway login, as Supabase/PostgREST uses it (0010: only it may assert a JWT identity)
        c.execute("do $$ begin if not exists (select 1 from pg_roles where rolname = 'authenticator') then "
                  "create role authenticator login noinherit; end if; end $$")
        c.execute("grant profit_centres_app to authenticator")
        for login, group in [("pc_pipeline", "profit_centres_app"), ("pc_schema_owner", "profit_centres_reader"),
                             *[(r, "profit_centres_reader") for r in READERS]]:
            c.execute(f"do $$ begin if not exists (select 1 from pg_roles where rolname = '{login}') then "
                      f"create role \"{login}\" login; end if; end $$")
            c.execute(f'grant {group} to "{login}"')
        c.execute("insert into profit_centres.user_roles (actor, role, granted_by) values "
                  "('pc_pipeline', 'pipeline', 't'), ('finance@example.test', 'finance', 't'), "
                  "('reviewer@example.test', 'reviewer', 't'), ('alex@example.test', 'cost_owner', 't'), "
                  "('sam@example.test', 'cost_owner', 't'), ('pc_schema_owner', 'reviewer', 't')")
    yield name
    with admin() as c:
        c.execute(f"drop database if exists {name} with (force)")


@pytest.fixture(scope="session")
def loaded_template(empty_template):
    name = f"pc_rt1_{uuid.uuid4().hex[:10]}"
    with admin() as c:
        c.execute(f"create database {name} template {empty_template}")
    with psycopg.connect(info(name), autocommit=True) as s:
        s.execute("insert into profit_centres.legal_entities (name, status, confirmed_by, evidence) values "
                  "('Geidi IT Services', 'confirmed', 'finance@example.test', 'synthetic')")
        it = s.execute("insert into profit_centres.cost_centres (code, name, centre_type, authority, authority_ref, status, "
                       "effective_from, approved_by, approval_evidence) values ('CC-TEST-IT', 'Synthetic IT', 'cost', 'omega', "
                       "'synthetic:it', 'approved', '2026-01-01', 'finance@example.test', 'synthetic') returning id").fetchone()[0]
        s.execute("insert into profit_centres.ownership_assignments (subject_supplier, owner_upn, cost_centre_id, evidence, "
                  "confidence, effective_from) values ('Example Cloud', 'alex@example.test', %s, 'synthetic', 'high', '2026-01-01'), "
                  "('Demo Contractor', 'alex@example.test', null, 'synthetic', 'medium', '2026-01-01'), "
                  "('Sample Licences', 'sam@example.test', null, 'synthetic', 'low', '2026-01-01')", (it,))
        s.execute("insert into profit_centres.business_unit_mappings (source_system, source_business_unit, cost_centre_id, "
                  "effective_from, status, evidence, approved_by) values ('fiscus', 'IT', %s, '2026-07-01', 'approved', 's', "
                  "'finance@example.test')", (it,))
        s.execute("insert into profit_centres.cost_approval_rules (rule_code, owner_upn, subject, max_amount, currency, "
                  "tolerance_pct, valid_from, valid_to, created_by) values ('R-001', 'alex@example.test', 'Example Cloud', "
                  "1200.00, 'AUD', 5, '2026-07-01', '2026-12-31', 't')")
    load(name)
    decide = ("insert into profit_centres.cost_approval_decisions (expense_line_id, period, owner_upn, decision, decided_at, channel) "
              "select id, '2026-10', %s, %s, %s, 'test' from profit_centres.expense_lines where source_id = %s and line_index = 1")
    with as_app(name, "alex@example.test") as a:
        a.execute(decide, ("alex@example.test", "approved", "2026-11-03T09:00:00+08:00", "B-77"))
    with as_app(name, "sam@example.test") as s:
        s.execute(decide, ("sam@example.test", "queried", "2026-11-02T09:00:00+08:00", "INV-1102"))
        s.execute(decide, ("sam@example.test", "approved", "2026-11-04T09:00:00+08:00", "INV-1102"))
    yield name
    with admin() as c:
        c.execute(f"drop database if exists {name} with (force)")


def clone(template: str) -> str:
    name = f"pc_r_{uuid.uuid4().hex[:10]}"
    with admin() as c:
        c.execute(f"create database {name} template {template}")
    return name


@pytest.fixture
def loaded(loaded_template):
    name = clone(loaded_template)
    yield name
    with admin() as c:
        c.execute(f"drop database if exists {name} with (force)")


@pytest.fixture
def empty(empty_template):
    name = clone(empty_template)
    yield name
    with admin() as c:
        c.execute(f"drop database if exists {name} with (force)")


def fetch(dbname: str, login: str | None, month: str = "2026-10", claims: str | None = None):
    with psycopg.connect(info(dbname, login), autocommit=False) as conn:
        conn.read_only = True
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
        try:
            if claims:
                conn.execute("select set_config('request.jwt.claims', %s, true)", (json.dumps({"email": claims}),))
            return reporting.fetch(conn, month)
        finally:
            conn.rollback()


def page(dbname: str, login: str, month: str = "2026-10") -> str:
    return reporting.render(fetch(dbname, login, month))


def snapshot(dbname: str) -> dict[str, int]:
    with psycopg.connect(info(dbname), autocommit=True) as s:
        tables = [r[0] for r in s.execute("select tablename from pg_tables where schemaname = 'profit_centres' order by 1")]
        return {t: s.execute(f"select count(*) from profit_centres.{t}").fetchone()[0] for t in tables}


# --- content ---

def test_empty_database_says_so(empty):
    html = page(empty, "finance@example.test")
    assert "No accounting expense lines are stored for 2026-10." in html
    assert "No import run recorded for 2026-10" in html
    assert "No approved Business Unit mapping is in force this month." in html
    assert "Not available: no lines this month." in html


def test_monthly_totals_by_currency_once_each(loaded):
    r = fetch(loaded, "finance@example.test")
    assert len(r.lines) == 6 and {l.line_id for l in r.lines} == {l.line_id for l in r.lines}
    html = reporting.render(r)
    overview = html.split('id="overview"')[1].split('id="owners"')[0]
    assert '<span class="cur">AUD</span> 1,660.00' in overview and '<span class="cur">PHP</span> 10,099.00' in overview
    assert "11,759" not in html  # never AUD + PHP
    assert "card or bank spend totals are not available" in html  # evidence is never money here


def test_ownership_centre_and_approval_states(loaded):
    r = fetch(loaded, "finance@example.test")
    by_supplier = {(l.supplier, str(l.amount)): l for l in r.lines}
    assert by_supplier[("Example Cloud", "1250.00")].centre == "CC-TEST-IT"
    assert reporting._approval(by_supplier[("Example Cloud", "1250.00")]) == ("Covered by rule R-001", "info")
    assert reporting._approval(by_supplier[("Example Cloud", "-30.00")]) == ("Awaiting decision", "neutral")  # credits never by rule
    assert reporting._approval(by_supplier[("Demo Contractor", "10000.00")]) == ("Approved", "good")
    assert reporting._approval(by_supplier[("Sample Licences", "400.00")]) == ("Approved", "good")  # latest of queried → approved
    assert reporting._approval(by_supplier[("Unowned Supplier", "99.00")]) == ("No owner", "bad")
    html = reporting.render(r)
    assert "Integrity check passed" in html and ">Superseded</span>" in html and ">In effect</span>" in html


def test_repeated_imports_do_not_multiply_totals(loaded):
    first = fetch(loaded, "finance@example.test")
    load(loaded)
    load(loaded)
    again = fetch(loaded, "finance@example.test")
    assert [(l.line_id, l.amount) for l in again.lines] == [(l.line_id, l.amount) for l in first.lines]
    assert len([r for r in again.runs if r[2] == "succeeded"]) == 3
    assert "3 successful imports touch this month" in reporting.render(again)


def test_failed_runs_are_shown_with_their_error_class(loaded):
    bad = persistence.build_payload(build(V0, REGISTERS, "2026-10"))
    # a new line (an existing one would be "unchanged" before any constraint is reached)
    bad.expense_lines[0] = {**bad.expense_lines[0], "line_id": "el_" + "f" * 16, "currency": "aud"}
    with psycopg.connect(info(loaded, "pc_pipeline"), autocommit=True) as c:
        with pytest.raises(persistence.LoadError):
            persistence.load(c, bad, {"period": "2026-10"})
    html = page(loaded, "finance@example.test")
    assert "rolled back (SQLSTATE 23514)" in html and "1 failed import attempt(s)" in html


def test_open_and_resolved_exceptions_are_separate(loaded):
    before = fetch(loaded, "finance@example.test")
    open_before = [x for x in before.exceptions if x["status"] == "open"]
    with as_app(loaded, "finance@example.test") as f:
        f.execute("update profit_centres.financial_exceptions set status = 'resolved', resolution = 'owner confirmed' "
                  "where subject = 'Unowned Supplier @ Geidi Pty Ltd'")
    after = fetch(loaded, "finance@example.test")
    assert len([x for x in after.exceptions if x["status"] == "open"]) == len(open_before) - 1
    html = reporting.render(after)
    assert "Resolved or dismissed <span class=\"count\">(1)</span>" in html and "owner confirmed" in html


def test_month_selection_is_explicit(loaded):
    november = fetch(loaded, "finance@example.test", "2026-11")
    september = fetch(loaded, "finance@example.test", "2026-09")
    assert november.lines == [] and [l.supplier for l in september.lines] == ["Example Cloud"]


# --- permissions and identity ---

def test_cost_owner_sees_only_their_own_decisions(loaded):
    sam = fetch(loaded, "sam@example.test")
    states = {(l.supplier, str(l.amount)): reporting._approval(l)[0] for l in sam.lines}
    assert states[("Example Cloud", "1250.00")] == "Not visible to your role"
    assert states[("Demo Contractor", "10000.00")] == "Not visible to your role"  # alex approved it; sam may not see that
    assert states[("Sample Licences", "400.00")] == "Approved"
    assert {d[1] for d in sam.decisions} == {"sam@example.test"}
    assert sam.chain_problems is None and sam.evidence is None
    html = reporting.render(sam)
    assert "Your role sees only your own decisions." in html and "Not available to your role" in html
    assert "Decisions on 3 line(s) owned by others are not visible to your role." in html  # alex's 3; the unowned line is not hidden


def test_reviewer_sees_all_decisions_but_no_evidence(loaded):
    r = fetch(loaded, "reviewer@example.test")
    assert {d[1] for d in r.decisions} == {"alex@example.test", "sam@example.test"}
    assert r.evidence is None and r.chain_problems == []


def test_finance_sees_evidence_counts_only_as_counts(loaded):
    r = fetch(loaded, "finance@example.test")
    assert r.evidence and all(len(row) == 4 for row in r.evidence)
    assert {(s, k) for s, k, *_ in r.evidence} == {("fiscus", "card_payment"), ("fiscus", "card_fee"), ("synthetic-recon", "bank_line")}


@pytest.mark.parametrize("login, message", [
    ("stranger@example.test", "no active role"),
    ("pc_pipeline", "can write"),
    (None, "superuser"),
])
def test_unsuitable_logins_are_refused(loaded, login, message):
    with pytest.raises(reporting.ReportError, match=message):
        fetch(loaded, login)


def test_schema_owner_is_refused(loaded):
    with psycopg.connect(info(loaded), autocommit=True) as s:
        s.execute("alter schema profit_centres owner to pc_schema_owner")
    with pytest.raises(reporting.ReportError, match="schema owner"):
        fetch(loaded, "pc_schema_owner")


def test_client_supplied_identity_is_refused(loaded):
    with pytest.raises(reporting.ReportError, match="request.jwt.claims"):
        fetch(loaded, "sam@example.test", claims="finance@example.test")


def test_effective_decisions_view_respects_rls(loaded):
    """Regression for 0009: the view ran with its owner's rights and showed every decision."""
    with as_app(loaded, "sam@example.test") as s:
        assert s.execute("select count(*) from profit_centres.effective_cost_decisions").fetchone()[0] == 1
    with as_app(loaded, "stranger@example.test") as x:
        assert x.execute("select count(*) from profit_centres.effective_cost_decisions").fetchone()[0] == 0
    with psycopg.connect(info(loaded, "sam@example.test"), autocommit=True) as s:  # the reader role, too
        assert s.execute("select count(*) from profit_centres.effective_cost_decisions").fetchone()[0] == 1


# --- read-only, sensitive data, stability ---

def test_reader_logins_cannot_write_even_outside_a_read_only_transaction(loaded):
    with psycopg.connect(info(loaded, "finance@example.test"), autocommit=True) as f:
        for sql in ("insert into profit_centres.legal_entities (name) values ('SYNTHETIC X')",
                    "update profit_centres.financial_exceptions set status = 'dismissed', resolution = 'x'",
                    "delete from profit_centres.expense_lines",
                    "select profit_centres.raise_exception_once(gen_random_uuid(), '{}'::jsonb)"):
            with pytest.raises(psycopg.Error, match="permission denied"):
                f.execute(sql)


def test_the_reporting_transaction_is_read_only(loaded):
    with psycopg.connect(info(loaded, "pc_pipeline"), autocommit=False) as c:  # a login that could write
        c.read_only = True
        with pytest.raises(psycopg.Error, match="read-only transaction"):
            c.execute("insert into profit_centres.processing_runs (run_kind, tool_version) values ('run', 't')")
        c.rollback()


def test_review_db_changes_nothing_and_is_stable(loaded, monkeypatch, tmp_path, capsys):
    before = snapshot(loaded)
    dsn = info(loaded, "finance@example.test")
    monkeypatch.setenv(REPORTING_URL_ENV, dsn)
    assert main(["review-db", "--month", "2026-10", "--out", str(tmp_path / "a")]) == 0
    assert main(["review-db", "--month", "2026-10", "--out", str(tmp_path / "b")]) == 0
    assert snapshot(loaded) == before  # including audit_events and processing_runs
    a = (tmp_path / "a/db-reviews/2026-10/index.html").read_bytes()
    assert a == (tmp_path / "b/db-reviews/2026-10/index.html").read_bytes()
    out = capsys.readouterr()
    manifest = (tmp_path / "a/db-reviews/2026-10/report_manifest.json").read_text(encoding="utf-8")
    for text in (out.out + out.err, manifest, a.decode("utf-8")):
        assert dsn not in text and loaded not in text


def test_sensitive_identifiers_never_reach_the_page(loaded):
    for login in ("finance@example.test", "reviewer@example.test", "sam@example.test"):
        html = page(loaded, login)
        for word in SENSITIVE:
            assert word not in html, (login, word)


def test_user_controlled_values_are_escaped(empty, tmp_path):
    hostile = tmp_path / "v0.csv"
    rows = V0.read_text(encoding="utf-8").splitlines()
    rows.append('Geidi IT Services,INV-<b>,1,2026-10-22,"<script>alert(1)</script>",6-999,"<img src=x onerror=alert(1)>",5.00,AUD,,,')
    hostile.write_text("\n".join(rows) + "\n", encoding="utf-8")
    p = persistence.build_payload(build(hostile, REGISTERS, "2026-10"))
    with psycopg.connect(info(empty, "pc_pipeline"), autocommit=True) as c:
        persistence.load(c, p, {"period": "2026-10"})
    html = page(empty, "finance@example.test")
    assert "<script" not in html.lower() and "<img" not in html.lower() and "<b>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
