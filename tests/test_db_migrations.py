"""Migrations, constraints and permissions against a real, disposable PostgreSQL.

Runs only when PROFIT_CENTRES_TEST_DATABASE_URL points at a throwaway server where the
user may create databases and roles (docs/DATABASE.md §4). Each test gets a fresh
database cloned from a migrated, seeded template. Synthetic data only.
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import date
from pathlib import Path

import pytest

URL = os.environ.get("PROFIT_CENTRES_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not URL, reason="PROFIT_CENTRES_TEST_DATABASE_URL not set: database integration tests not run")
psycopg = pytest.importorskip("psycopg") if URL else None

from profit_centres import approvals, db  # noqa: E402
from profit_centres.sources import cost_review_v0  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
CLOUD_LINE, LICENCE_LINE = "el_410293ea3b3a56f2", "el_ccd603c7c53712c5"
ENTITY_A = "11111111-1111-4111-8111-111111111111"
IT, SALES, MKT = ("aaaaaaaa-0000-4000-8000-000000000001", "aaaaaaaa-0000-4000-8000-000000000002",
                  "aaaaaaaa-0000-4000-8000-000000000003")
RULE = "bbbbbbbb-0000-4000-8000-000000000001"
SEED_RUN = "cccccccc-0000-4000-8000-000000000001"


def conninfo(dbname: str) -> str:
    return psycopg.conninfo.make_conninfo(URL, dbname=dbname)


def admin():
    return psycopg.connect(URL, autocommit=True)


@pytest.fixture(scope="session")
def template():
    name = f"pc_tpl_{uuid.uuid4().hex[:10]}"
    with admin() as c:
        c.execute(f"create database {name}")
    with psycopg.connect(conninfo(name), autocommit=True) as c:
        db.apply(c, db.migration_files())
        # The gateway login, as Supabase/PostgREST uses it (0010: only it may assert a JWT identity)
        c.execute("do $$ begin if not exists (select 1 from pg_roles where rolname = 'authenticator') then "
                  "create role authenticator login noinherit; end if; end $$")
        c.execute("grant profit_centres_app to authenticator")
        c.execute("set profit_centres.allow_synthetic_seed = 'on'")
        c.execute(db.SYNTHETIC_SEED.read_text(encoding="utf-8"))
    yield name
    with admin() as c:
        c.execute(f"drop database if exists {name} with (force)")


@pytest.fixture
def database(template):
    name = f"pc_t_{uuid.uuid4().hex[:10]}"
    with admin() as c:
        c.execute(f"create database {name} template {template}")
    yield conninfo(name)
    with admin() as c:
        c.execute(f"drop database if exists {name} with (force)")


@pytest.fixture
def empty_database():
    name = f"pc_e_{uuid.uuid4().hex[:10]}"
    with admin() as c:
        c.execute(f"create database {name}")
    yield conninfo(name)
    with admin() as c:
        c.execute(f"drop database if exists {name} with (force)")


def as_actor(info: str, actor: str):
    """A signed-in user, the way Supabase does it: the gateway login sets the role and the JWT claim."""
    conn = psycopg.connect(psycopg.conninfo.make_conninfo(info, user="authenticator"), autocommit=True)
    conn.execute("set role profit_centres_app")
    conn.execute("select set_config('request.jwt.claims', %s, false)", (json.dumps({"email": actor}),))
    return conn


def superuser(info: str):
    return psycopg.connect(info, autocommit=True)


def line(conn, line_id: str) -> str:
    return conn.execute("select id from profit_centres.expense_lines where line_id = %s", (line_id,)).fetchone()[0]


def decide(conn, line_id: str, owner: str, decision: str = "approved", rule: str | None = None,
           decided_at: str = "2026-11-03T09:00:00+08:00", **extra):
    cols = {"expense_line_id": line(conn, line_id), "period": "2026-10", "owner_upn": owner, "decision": decision,
            "rule_id": rule, "decided_at": decided_at, "channel": "test", **extra}
    names = ", ".join(cols)
    marks = ", ".join(["%s"] * len(cols))
    return conn.execute(f"insert into profit_centres.cost_approval_decisions ({names}) values ({marks}) returning *",
                        list(cols.values())).fetchone()


# --- clean migrations, re-application, rollback ---

def test_clean_migration_creates_everything(empty_database):
    with superuser(empty_database) as c:
        assert db.apply(c, db.migration_files()) == [p.name for p in db.migration_files()]
        versions = [r[0] for r in c.execute("select version from profit_centres.schema_migrations order by version")]
        assert versions == [p.name[:4] for p in db.migration_files()]  # every file, in order
        assert versions[:7] == [f"{i:04d}" for i in range(1, 8)]
        tables = {r[0] for r in c.execute("select tablename from pg_tables where schemaname = 'profit_centres'")}
        assert {"legal_entities", "cost_centres", "business_unit_mappings", "ownership_assignments",
                "cost_approval_rules", "cost_approval_decisions", "payment_approval_decisions", "evidence_references",
                "settlement_links", "revenue_evidence_links", "cost_allocations", "allocation_lines",
                "financial_exceptions", "processing_runs", "run_inputs", "audit_events", "expense_lines"} <= tables
        no_rls = c.execute("select relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
                           "where n.nspname = 'profit_centres' and c.relkind = 'r' and not c.relrowsecurity").fetchall()
        assert no_rls == []


def test_no_floating_point_columns_and_no_public_grants(database):
    with superuser(database) as c:
        floats = c.execute("select table_name, column_name from information_schema.columns where table_schema = "
                           "'profit_centres' and data_type in ('real', 'double precision', 'money')").fetchall()
        assert floats == []
        public = c.execute("select table_name, privilege_type from information_schema.role_table_grants "
                           "where table_schema = 'profit_centres' and grantee in ('PUBLIC', 'anon')").fetchall()
        assert public == []
        deletes = c.execute("select table_name from information_schema.role_table_grants where table_schema = "
                            "'profit_centres' and grantee = 'profit_centres_app' and privilege_type in ('DELETE', 'TRUNCATE')").fetchall()
        assert deletes == []


def test_reapplying_a_migration_is_refused_and_changes_nothing(database):
    with superuser(database) as c:
        before = c.execute("select count(*) from profit_centres.schema_migrations").fetchone()[0]
        with pytest.raises(psycopg.Error, match="migration 0004 already applied"):
            c.execute(db.migration_files()[3].read_text(encoding="utf-8"))
        c.execute("rollback")
        assert c.execute("select count(*) from profit_centres.schema_migrations").fetchone()[0] == before


def test_a_failing_migration_leaves_no_trace(empty_database):
    with superuser(empty_database) as c:
        db.apply(c, db.migration_files()[:1])
        broken = db.migration_files()[1].read_text(encoding="utf-8").replace("commit;", "select no_such_function();\ncommit;")
        with pytest.raises(psycopg.Error, match="no_such_function"):
            c.execute(broken)
        c.execute("rollback")
        assert c.execute("select to_regclass('profit_centres.legal_entities')").fetchone()[0] is None
        assert [r[0] for r in c.execute("select version from profit_centres.schema_migrations")] == ["0001"]


def test_seed_is_refused_without_the_flag(empty_database):
    with superuser(empty_database) as c:
        db.apply(c, db.migration_files())
        with pytest.raises(psycopg.Error, match="synthetic seed refused"):
            c.execute(db.SYNTHETIC_SEED.read_text(encoding="utf-8"))
        c.execute("rollback")
        assert c.execute("select count(*) from profit_centres.user_roles").fetchone()[0] == 0


# --- constraints ---

@pytest.mark.parametrize("sql, message", [
    ("insert into profit_centres.cost_approval_rules (rule_code, owner_upn, subject, max_amount, currency, tolerance_pct, "
     "valid_from, valid_to) values ('X', 'alex@example.test', 'S', 10, 'aud', 0, '2026-01-01', '2026-02-01')", "currency_check"),
    ("insert into profit_centres.cost_approval_rules (rule_code, owner_upn, subject, max_amount, currency, tolerance_pct, "
     "valid_from, valid_to) values ('X', 'alex@example.test', 'S', -1, 'AUD', 0, '2026-01-01', '2026-02-01')", "max_amount_check"),
    ("insert into profit_centres.cost_approval_rules (rule_code, owner_upn, subject, max_amount, currency, tolerance_pct, "
     "valid_from, valid_to) values ('X', 'alex@example.test', 'S', 1, 'AUD', 0, '2026-03-01', '2026-02-01')", "check"),
    (f"insert into profit_centres.business_unit_mappings (source_system, source_business_unit, cost_centre_id, effective_from, "
     f"status, evidence, approved_by) values ('fiscus', 'unknown', '{IT}', '2026-07-01', 'approved', 'e', 'f@example.test')", "check"),
    (f"insert into profit_centres.business_unit_mappings (source_system, source_business_unit, cost_centre_id, effective_from, "
     f"status) values ('fiscus', 'Sales', '{SALES}', '2026-07-01', 'approved')", "check"),
    (f"insert into profit_centres.business_unit_mappings (source_system, source_business_unit, cost_centre_id, effective_from, "
     f"status, evidence, approved_by) values ('fiscus', 'it', '{SALES}', '2026-10-01', 'approved', 'e', 'f@example.test')",
     "overlapping period in business_unit_mappings"),
    ("insert into profit_centres.ownership_assignments (subject_supplier, owner_upn, evidence, confidence, effective_from) "
     "values ('example cloud', 'sam@example.test', 'e', 'high', '2026-06-01')", "overlapping period in ownership_assignments"),
    ("insert into profit_centres.cost_centres (code, name, centre_type, authority, authority_ref, status, effective_from) "
     "values ('CC-TEST-X', 'x', 'cost', 'omega', 'synthetic:x', 'approved', '2026-01-01')", "check"),
    ("insert into profit_centres.cost_centres (code, name, centre_type, authority, authority_ref, effective_from) "
     "values ('CC-TEST-Y', 'y', 'cost', 'ledger', 'synthetic:y', '2026-01-01')", "authority_check"),
])
def test_constraints_reject_bad_rows(database, sql, message):
    with superuser(database) as c:
        with pytest.raises(psycopg.Error, match=message):
            c.execute(sql)


def test_rejected_unknown_mapping_and_proposal_beside_approval_are_allowed(database):
    with superuser(database) as c:
        c.execute(f"insert into profit_centres.business_unit_mappings (source_system, source_business_unit, cost_centre_id, "
                  f"effective_from, status) values ('fiscus', 'IT', '{SALES}', '2026-10-01', 'proposed')")


# --- approval immutability and the hash chain ---

def test_cost_decisions_cannot_be_changed_by_anyone(database):
    with as_actor(database, "alex@example.test") as alex:
        decide(alex, CLOUD_LINE, "alex@example.test")
    with superuser(database) as c:
        for sql in ("update profit_centres.cost_approval_decisions set decision = 'rejected'",
                    "delete from profit_centres.cost_approval_decisions",
                    "truncate profit_centres.cost_approval_decisions cascade"):
            with pytest.raises(psycopg.Error, match="append-only"):
                c.execute(sql)
    for actor in ("alex@example.test", "finance@example.test", "admin@example.test"):
        with as_actor(database, actor) as conn:
            with pytest.raises(psycopg.Error, match="permission denied"):
                conn.execute("update profit_centres.cost_approval_decisions set note = 'x'")
            with pytest.raises(psycopg.Error, match="permission denied"):
                conn.execute("delete from profit_centres.cost_approval_decisions")


def test_payment_decisions_and_audit_are_append_only(database):
    with as_actor(database, "payments@example.test") as p:
        p.execute("insert into profit_centres.payment_approval_decisions (payment_ref, decision, decided_at, decided_by) "
                  "values ('xero:bill:SYNTHETIC-1', 'approved', now(), 'spoofed@example.test')")
    with superuser(database) as c:
        assert c.execute("select decided_by from profit_centres.payment_approval_decisions").fetchone()[0] == "payments@example.test"
        for table in ("payment_approval_decisions", "audit_events"):
            with pytest.raises(psycopg.Error, match="append-only"):
                c.execute(f"delete from profit_centres.{table}")


def test_chain_verifies_and_detects_tampering(database):
    with as_actor(database, "alex@example.test") as alex:
        first = decide(alex, CLOUD_LINE, "alex@example.test", "queried", decided_at="2026-11-02T09:00:00+08:00")
        decide(alex, CLOUD_LINE, "alex@example.test", "approved", decided_at="2026-11-03T09:00:00+08:00")
    with as_actor(database, "sam@example.test") as sam:
        decide(sam, LICENCE_LINE, "sam@example.test")
    with superuser(database) as c:
        assert c.execute("select * from profit_centres.verify_cost_decision_chain()").fetchall() == []
        rows = c.execute("select chain_pos, prev_hash is null from profit_centres.cost_approval_decisions order by chain_pos").fetchall()
        assert rows == [(1, True), (2, False), (3, False)]
        c.execute("alter table profit_centres.cost_approval_decisions disable trigger cost_decisions_append_only")
        c.execute("update profit_centres.cost_approval_decisions set note = 'edited' where chain_pos = 2")
        c.execute("alter table profit_centres.cost_approval_decisions enable trigger cost_decisions_append_only")
        assert c.execute("select * from profit_centres.verify_cost_decision_chain()").fetchall() == [
            (2, "row_hash does not match the row content")]
        effective = c.execute("select decision from profit_centres.effective_cost_decisions where expense_line_id = %s",
                              (line(c, CLOUD_LINE),)).fetchone()[0]
        assert effective == "approved"
        assert first is not None


def test_recorder_is_set_by_the_database(database):
    with as_actor(database, "alex@example.test") as alex:
        row = decide(alex, CLOUD_LINE, "alex@example.test", recorded_by="someone.else@example.test")
    with superuser(database) as c:
        assert c.execute("select recorded_by from profit_centres.cost_approval_decisions").fetchone()[0] == "alex@example.test"
        assert row is not None


# --- permission boundaries ---

def test_users_without_a_role_see_nothing(database):
    with as_actor(database, "stranger@example.test") as s:
        for table in ("expense_lines", "cost_approval_rules", "ownership_assignments", "financial_exceptions",
                      "evidence_references", "audit_events", "user_roles", "cost_centres"):
            assert s.execute(f"select count(*) from profit_centres.{table}").fetchone()[0] == 0, table
        with pytest.raises(psycopg.Error, match="row-level security"):
            s.execute("insert into profit_centres.legal_entities (name) values ('SYNTHETIC X')")


def test_owners_record_only_their_own_cost_decisions(database):
    with as_actor(database, "alex@example.test") as alex:
        with pytest.raises(psycopg.Error, match="row-level security"):
            decide(alex, LICENCE_LINE, "sam@example.test")
    with as_actor(database, "sam@example.test") as sam:
        with pytest.raises(psycopg.Error, match="only the accountable owner"):
            decide(sam, CLOUD_LINE, "sam@example.test")
    with as_actor(database, "finance@example.test") as fin:
        with pytest.raises(psycopg.Error, match="row-level security"):
            decide(fin, CLOUD_LINE, "alex@example.test")


def test_owners_see_only_their_own_decisions_and_finance_sees_all(database):
    with as_actor(database, "alex@example.test") as alex:
        decide(alex, CLOUD_LINE, "alex@example.test")
    with as_actor(database, "sam@example.test") as sam:
        decide(sam, LICENCE_LINE, "sam@example.test")
        assert sam.execute("select count(*) from profit_centres.cost_approval_decisions").fetchone()[0] == 1
    for actor, expected in (("finance@example.test", 2), ("reviewer@example.test", 2), ("payments@example.test", 0)):
        with as_actor(database, actor) as conn:
            assert conn.execute("select count(*) from profit_centres.cost_approval_decisions").fetchone()[0] == expected, actor


def test_payment_and_cost_approval_are_separate_capabilities(database):
    with as_actor(database, "alex@example.test") as alex:
        with pytest.raises(psycopg.Error, match="row-level security"):
            alex.execute("insert into profit_centres.payment_approval_decisions (payment_ref, decision, decided_at, decided_by) "
                         "values ('xero:bill:SYNTHETIC-1', 'approved', now(), 'x')")
        assert alex.execute("select count(*) from profit_centres.payment_approval_decisions").fetchone()[0] == 0
    with as_actor(database, "payments@example.test") as p:
        # Refused by the ownership trigger (it runs first) or by RLS: either is correct
        with pytest.raises(psycopg.Error, match="only the accountable owner|row-level security"):
            decide(p, CLOUD_LINE, "payments@example.test")
        assert p.execute("select count(*) from profit_centres.cost_approval_decisions").fetchone()[0] == 0


def test_admin_grants_others_but_never_themselves(database):
    with as_actor(database, "admin@example.test") as a:
        a.execute("insert into profit_centres.user_roles (actor, role) values ('new@example.test', 'reviewer')")
        with pytest.raises(psycopg.Error, match="row-level security"):
            a.execute("insert into profit_centres.user_roles (actor, role) values ('admin@example.test', 'finance')")
    with as_actor(database, "finance@example.test") as f:
        with pytest.raises(psycopg.Error, match="row-level security"):
            f.execute("insert into profit_centres.user_roles (actor, role) values ('x@example.test', 'reviewer')")
        assert f.execute("select count(*) from profit_centres.user_roles").fetchone()[0] == 1  # only their own


def test_sensitive_source_identifiers_are_finance_only(database):
    with as_actor(database, "reviewer@example.test") as r:
        assert r.execute("select count(*) from profit_centres.evidence_references").fetchone()[0] == 0
        assert r.execute("select count(*) from profit_centres.source_account_entities").fetchone()[0] == 0
        assert r.execute("select count(*) from profit_centres.revenue_evidence_links").fetchone()[0] == 0
    with as_actor(database, "finance@example.test") as f:
        assert f.execute("select count(*) from profit_centres.evidence_references").fetchone()[0] == 1


def test_the_app_can_delete_nothing(database):
    with as_actor(database, "finance@example.test") as f:
        for table in ("cost_centres", "ownership_assignments", "financial_exceptions", "expense_lines", "user_roles"):
            with pytest.raises(psycopg.Error, match="permission denied"):
                f.execute(f"delete from profit_centres.{table}")


def test_rules_keep_their_terms_and_are_revoked_once(database):
    with as_actor(database, "alex@example.test") as alex:
        with pytest.raises(psycopg.Error, match="permission denied"):
            alex.execute("update profit_centres.cost_approval_rules set max_amount = 99999")
        alex.execute("update profit_centres.cost_approval_rules set revoked_at = '2026-10-15', revocation_reason = 'supplier changed'")
        with pytest.raises(psycopg.Error, match="already revoked"):
            alex.execute("update profit_centres.cost_approval_rules set revoked_at = '2026-10-16', revocation_reason = 'again'")
    with as_actor(database, "sam@example.test") as sam:
        assert sam.execute("update profit_centres.cost_approval_rules set revoked_at = '2026-10-15', "
                           "revocation_reason = 'x'").rowcount == 0  # not sam's rule: RLS hides it


# --- referential integrity and rollback ---

def test_unknown_line_is_rejected(database):
    with superuser(database) as c:
        with pytest.raises(psycopg.Error):
            c.execute("insert into profit_centres.cost_allocations (expense_line_id, run_id, driver, basis) "
                      f"values (gen_random_uuid(), '{SEED_RUN}', 'seats', 'synthetic')")


def test_allocation_must_total_the_line_or_nothing_is_kept(database):
    with as_actor(database, "finance@example.test") as f:
        with pytest.raises(psycopg.Error, match="lines total 1000.00, expense line is 1250.00"):
            with f.transaction():
                aid = f.execute("insert into profit_centres.cost_allocations (expense_line_id, run_id, driver, basis) "
                                "values (%s, %s, 'seats', 'synthetic') returning id", (line(f, CLOUD_LINE), SEED_RUN)).fetchone()[0]
                f.execute("insert into profit_centres.allocation_lines (allocation_id, cost_centre_id, driver_quantity, share_pct, amount) "
                          "values (%s, %s, 4, 100, 1000.00)", (aid, IT))
        assert f.execute("select count(*) from profit_centres.cost_allocations").fetchone()[0] == 0
        with f.transaction():
            aid = f.execute("insert into profit_centres.cost_allocations (expense_line_id, run_id, driver, basis) "
                            "values (%s, %s, 'seats', 'synthetic') returning id", (line(f, CLOUD_LINE), SEED_RUN)).fetchone()[0]
            f.execute("insert into profit_centres.allocation_lines (allocation_id, cost_centre_id, driver_quantity, share_pct, amount) "
                      "values (%s, %s, 1, 50, 625.00), (%s, %s, 1, 50, 625.00)", (aid, IT, aid, SALES))
        assert f.execute("select sum(amount) from profit_centres.allocation_lines").fetchone()[0] == 1250


def test_allocation_only_to_an_approved_centre(database):
    with as_actor(database, "finance@example.test") as f:
        with pytest.raises(psycopg.Error, match="approved centre"):
            with f.transaction():
                aid = f.execute("insert into profit_centres.cost_allocations (expense_line_id, run_id, driver, basis) "
                                "values (%s, %s, 'seats', 'synthetic') returning id", (line(f, CLOUD_LINE), SEED_RUN)).fetchone()[0]
                f.execute("insert into profit_centres.allocation_lines (allocation_id, cost_centre_id, driver_quantity, share_pct, amount) "
                          "values (%s, %s, 1, 100, 1250.00)", (aid, MKT))


def test_finished_runs_are_frozen(database):
    with as_actor(database, "pc_pipeline") as p:  # the seed gives pc_pipeline the pipeline role
        p.execute("insert into profit_centres.processing_runs (run_kind, tool_version) values ('run', 't')")
    with as_actor(database, "reviewer@example.test") as r:
        with pytest.raises(psycopg.Error, match="row-level security"):
            r.execute("insert into profit_centres.processing_runs (run_kind, tool_version) values ('run', 't')")
    with superuser(database) as c:
        with pytest.raises(psycopg.Error, match="is finished"):
            c.execute(f"update profit_centres.processing_runs set outputs = '{{}}' where id = '{SEED_RUN}'")
        with pytest.raises(psycopg.Error, match="while run"):
            c.execute(f"insert into profit_centres.run_inputs (run_id, label, file_name, sha256) values "
                      f"('{SEED_RUN}', 'x', 'x.csv', '{'0' * 64}')")


# --- idempotent imports ---

def pipeline_run(conn) -> str:
    return conn.execute("insert into profit_centres.processing_runs (run_kind, tool_version) values ('import', 'test') "
                        "returning id").fetchone()[0]


def as_pipeline(info: str):
    conn = psycopg.connect(psycopg.conninfo.make_conninfo(info, user="authenticator"), autocommit=True)
    conn.execute("set role profit_centres_app")
    conn.execute("select set_config('request.jwt.claims', %s, false)", (json.dumps({"email": "pc_pipeline"}),))
    return conn


def test_expense_line_import_is_idempotent_and_never_overwrites(database):
    with as_pipeline(database) as p:
        run = pipeline_run(p)
        payload = {"line_id": "el_" + "1" * 16, "source_system": "xero", "source_id": "SYN-1", "line_index": 1,
                   "entity_name": "SYNTHETIC Entity A", "supplier": "Example Cloud", "account_code": "6-410",
                   "amount": "10.00", "currency": "AUD", "line_date": "2026-10-09", "fingerprint": "d" * 64}
        load = lambda pl: p.execute("select profit_centres.load_expense_line(%s, %s)", (run, json.dumps(pl))).fetchone()[0]
        assert load(payload) == "inserted"
        assert load(payload) == "unchanged"
        assert load({**payload, "amount": "11.00", "fingerprint": "e" * 64}) == "conflict"
        assert p.execute("select amount from profit_centres.expense_lines where line_id = %s", (payload["line_id"],)).fetchone()[0] == 10
        assert p.execute("select count(*) from profit_centres.financial_exceptions where category = 'conflicting_records' "
                         "and status = 'open'").fetchone()[0] == 1


def test_evidence_import_is_idempotent_and_keeps_conflicting_copies(database):
    with as_pipeline(database) as p:
        run = pipeline_run(p)
        ref = {"source_system": "fiscus", "account_ref": "SYNTHETIC balance AUD", "source_key": "P-2001",
               "evidence_kind": "card_payment", "occurred_on": "2026-10-04", "fingerprint": "f" * 64}
        rec = lambda r: p.execute("select profit_centres.record_evidence(%s, %s)", (run, json.dumps(r))).fetchone()[0]
        assert [rec(ref), rec(ref), rec({**ref, "fingerprint": "9" * 64})] == ["inserted", "unchanged", "conflict"]
        assert p.execute("select count(*) from profit_centres.evidence_references where source_key = 'P-2001'").fetchone()[0] == 2


# --- compatibility with the existing financial rules ---

def test_rule_covers_matches_the_python_evaluator(database):
    lines = cost_review_v0.load(FIXTURES / "cost_review_v0_sample.csv").lines
    rules, errors = approvals.load_rules(FIXTURES / "registers" / "approval_rules.csv")
    assert errors == []
    with superuser(database) as c:
        run = c.execute("insert into profit_centres.processing_runs (run_kind, tool_version) values ('import', 'test') returning id").fetchone()[0]
        for l in lines:
            c.execute("select profit_centres.load_expense_line(%s, %s)", (run, json.dumps({
                "line_id": l.line_id, "source_system": l.source_system, "source_id": l.source_id, "line_index": l.line_index,
                "entity_name": l.entity, "supplier": l.supplier, "account_code": l.account_code, "amount": str(l.amount),
                "currency": l.currency, "line_date": l.date.isoformat(), "fingerprint": hashlib.sha256(l.line_id.encode()).hexdigest()})))
        ids = {}
        for r in rules:
            ids[r.rule_id] = c.execute(
                "insert into profit_centres.cost_approval_rules (rule_code, owner_upn, subject, max_amount, currency, tolerance_pct, "
                "valid_from, valid_to, created_by, revoked_at, revoked_by, revocation_reason) values "
                "(%s, %s, %s, %s, %s, %s, %s, %s, 'test', %s, %s, %s) returning id",
                ("FX-" + r.rule_id, r.owner_upn, r.subject, r.max_amount, r.currency, r.tolerance_pct, r.valid_from, r.valid_to,
                 r.revoked_at, "test" if r.revoked_at else None, "fixture" if r.revoked_at else None)).fetchone()[0]
        compared = 0
        for l in lines:
            for r in rules:
                for owner in ("alex@example.test", "sam@example.test"):
                    python = approvals.evaluate(l, owner, [r]).rule is not None
                    sql = c.execute("select profit_centres.rule_covers(%s, %s, %s)", (ids[r.rule_id], line(c, l.line_id), owner)).fetchone()[0]
                    assert sql == python, (l.supplier, l.date, l.amount, r.rule_id, owner)
                    compared += 1
        assert compared == len(lines) * len(rules) * 2 and any(
            approvals.evaluate(l, "alex@example.test", rules).rule for l in lines)  # at least one real match


def test_auto_approval_needs_a_covering_rule_and_no_open_exception(database):
    with as_actor(database, "alex@example.test") as alex:
        decide(alex, CLOUD_LINE, "alex@example.test", "auto-approved-by-rule", rule=RULE)
    with superuser(database) as c:
        c.execute("insert into profit_centres.financial_exceptions (category, subject, reason, information_needed, expense_line_id) "
                  "values ('source_data', 's', 'r', 'i', %s)", (line(c, CLOUD_LINE),))
    with as_actor(database, "alex@example.test") as alex:
        with pytest.raises(psycopg.Error, match="open exception"):
            decide(alex, CLOUD_LINE, "alex@example.test", "auto-approved-by-rule", rule=RULE, decided_at="2026-11-04T09:00:00+08:00")
        decide(alex, CLOUD_LINE, "alex@example.test", "approved", decided_at="2026-11-05T09:00:00+08:00")  # a person still can
    with as_actor(database, "sam@example.test") as sam:
        with pytest.raises(psycopg.Error, match="does not cover"):
            decide(sam, LICENCE_LINE, "sam@example.test", "auto-approved-by-rule", rule=RULE)


def test_exceptions_are_resolved_once_by_finance(database):
    with superuser(database) as c:
        eid = c.execute("insert into profit_centres.financial_exceptions (category, subject, reason, information_needed) "
                        "values ('ownership', 's', 'r', 'i') returning id").fetchone()[0]
    with as_actor(database, "reviewer@example.test") as r:
        assert r.execute("update profit_centres.financial_exceptions set status = 'resolved', resolution = 'x'").rowcount == 0
    with as_actor(database, "finance@example.test") as f:
        f.execute("update profit_centres.financial_exceptions set status = 'resolved', resolution = 'owner confirmed' where id = %s", (eid,))
        with pytest.raises(psycopg.Error, match="already resolved"):
            f.execute("update profit_centres.financial_exceptions set status = 'dismissed', resolution = 'x' where id = %s", (eid,))
        assert f.execute("select resolved_by from profit_centres.financial_exceptions where id = %s", (eid,)).fetchone()[0] == "finance@example.test"


def test_links_need_a_second_person_and_a_hard_method(database):
    with superuser(database) as c:
        evidence = c.execute("select id from profit_centres.evidence_references").fetchone()[0]
    with as_actor(database, "finance@example.test") as f:
        sid = f.execute("insert into profit_centres.settlement_links (evidence_reference_id, expense_line_id, method, evidence) "
                        "values (%s, %s, 'manual', 'synthetic') returning id", (evidence, line(f, CLOUD_LINE))).fetchone()[0]
        with pytest.raises(psycopg.Error, match="cannot decide it"):
            f.execute("update profit_centres.settlement_links set status = 'verified' where id = %s", (sid,))
        rid = f.execute("insert into profit_centres.revenue_evidence_links (expense_line_id, revenue_system, revenue_record_id, "
                        "method, confidence, evidence) values (%s, 'cw', 'SYN-AGR-1', 'manual', 'medium', 'name match') returning id",
                        (line(f, CLOUD_LINE),)).fetchone()[0]
    with as_actor(database, "finance2@example.test") as f2:
        f2.execute("update profit_centres.settlement_links set status = 'verified' where id = %s", (sid,))
        with pytest.raises(psycopg.Error, match="check"):
            f2.execute("update profit_centres.revenue_evidence_links set status = 'verified' where id = %s", (rid,))
    with superuser(database) as c:
        assert c.execute("select decided_by from profit_centres.settlement_links").fetchone()[0] == "finance2@example.test"


def test_every_register_change_is_audited(database):
    with as_actor(database, "finance@example.test") as f:
        f.execute("update profit_centres.cost_centres set status = 'approved', approved_by = 'finance@example.test', "
                  "approval_evidence = 'synthetic' where code = 'CC-TEST-MKT'")
    with superuser(database) as c:
        row = c.execute("select actor, before ->> 'status', after ->> 'status' from profit_centres.audit_events "
                        "where table_name = 'cost_centres' and action = 'UPDATE'").fetchone()
        assert row == ("finance@example.test", "proposed", "approved")


def test_today_is_not_used_for_any_financial_date(database):
    with superuser(database) as c:
        assert c.execute("select period from profit_centres.expense_lines where line_id = %s", (CLOUD_LINE,)).fetchone()[0] == "2026-10"
        assert date(2026, 10, 3) == c.execute("select line_date from profit_centres.expense_lines where line_id = %s",
                                              (CLOUD_LINE,)).fetchone()[0]


def test_finance_can_keep_dated_registers_through_the_app_role(database):
    """Regression (found in 1.5B): overlap triggers must work for Finance, not only for the owner."""
    with as_actor(database, "finance@example.test") as f:
        f.execute("insert into profit_centres.ownership_assignments (subject_supplier, owner_upn, evidence, confidence, "
                  "effective_from) values ('Synthetic Supplier', 'alex@example.test', 'synthetic', 'high', '2026-01-01')")
        f.execute(f"insert into profit_centres.business_unit_mappings (source_system, source_business_unit, cost_centre_id, "
                  f"effective_from, status) values ('fiscus', 'Sales', '{SALES}', '2026-07-01', 'proposed')")
        f.execute(f"insert into profit_centres.source_account_entities (source_system, account_ref, legal_entity_id, "
                  f"effective_from, evidence, approved_by) values ('fiscus', 'SYNTHETIC balance AUD', '{ENTITY_A}', "
                  f"'2026-07-01', 'synthetic', 'finance@example.test')")
        with pytest.raises(psycopg.Error, match="overlapping period in ownership_assignments"):
            f.execute("insert into profit_centres.ownership_assignments (subject_supplier, owner_upn, evidence, confidence, "
                      "effective_from) values ('synthetic supplier', 'sam@example.test', 'synthetic', 'high', '2026-06-01')")


def test_the_overlap_helper_cannot_be_called_directly(database):
    """It builds SQL from its arguments and runs with owner rights: it must stay owner-only."""
    with as_actor(database, "finance@example.test") as f:
        with pytest.raises(psycopg.Error, match="permission denied for function assert_no_overlap"):
            f.execute("select profit_centres.assert_no_overlap('user_roles', 'x', 'true) or (select true', "
                      "gen_random_uuid(), current_date, null)")
