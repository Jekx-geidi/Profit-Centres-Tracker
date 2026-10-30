"""Security regression suite (Phase 1.5D) against a disposable PostgreSQL.

Every attack here was reproduced against 0001-0009 before migration 0010 fixed it, or is a
standing guarantee being re-checked. docs/DATABASE.md §11 lists the findings. Synthetic data only.
"""

from __future__ import annotations

import json
import os
import uuid

import pytest

URL = os.environ.get("PROFIT_CENTRES_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="PROFIT_CENTRES_TEST_DATABASE_URL not set: security integration tests not run")
psycopg = pytest.importorskip("psycopg") if URL else None

from profit_centres import db  # noqa: E402

CLOUD_LINE = "el_410293ea3b3a56f2"  # alex's line in the synthetic seed
READER = "reader.finance@example.test"


def info(dbname: str, user: str | None = None) -> str:
    return psycopg.conninfo.make_conninfo(URL, dbname=dbname, **({"user": user} if user else {}))


def admin():
    return psycopg.connect(URL, autocommit=True)


@pytest.fixture(scope="session")
def template():
    name = f"pc_stpl_{uuid.uuid4().hex[:10]}"
    with admin() as c:
        c.execute(f"create database {name}")
    with psycopg.connect(info(name), autocommit=True) as c:
        db.apply(c, db.migration_files())
        for login, group, extra in (("authenticator", "profit_centres_app", "noinherit"), ("pc_pipeline", "profit_centres_app", ""),
                                    (READER, "profit_centres_reader", ""), ("lurker@example.test", "profit_centres_reader", "")):
            c.execute(f"do $$ begin if not exists (select 1 from pg_roles where rolname = '{login}') then "
                      f"create role \"{login}\" login {extra}; end if; end $$")
            c.execute(f'grant {group} to "{login}"')
        c.execute("set profit_centres.allow_synthetic_seed = 'on'")
        c.execute(db.SYNTHETIC_SEED.read_text(encoding="utf-8"))
        c.execute(f"insert into profit_centres.user_roles (actor, role) values ('{READER}', 'finance')")
    # One decision each by alex and sam, one payment decision, one revenue link: things to try to read
    with gateway(name, "alex@example.test") as a:
        decide(a, "alex@example.test", CLOUD_LINE, "2026-11-03T09:00:00+08:00")
    with gateway(name, "sam@example.test") as s:
        decide(s, "sam@example.test", "el_ccd603c7c53712c5", "2026-11-03T09:00:00+08:00")
    with gateway(name, "payments@example.test") as p:
        p.execute("insert into profit_centres.payment_approval_decisions (payment_ref, decision, decided_at, decided_by) "
                  "values ('xero:bill:SYNTHETIC-1', 'approved', now(), 'x')")
    with gateway(name, "finance@example.test") as f:
        f.execute("insert into profit_centres.revenue_evidence_links (expense_line_id, revenue_system, revenue_record_id, method, "
                  "confidence, evidence) select id, 'cw', 'SYN-1', 'direct_id', 'high', 'synthetic' "
                  f"from profit_centres.expense_lines where line_id = '{CLOUD_LINE}'")
    yield name
    with admin() as c:
        c.execute(f"drop database if exists {name} with (force)")


@pytest.fixture
def dbname(template):
    name = f"pc_s_{uuid.uuid4().hex[:10]}"
    with admin() as c:
        c.execute(f"create database {name} template {template}")
    yield name
    with admin() as c:
        c.execute(f"drop database if exists {name} with (force)")


def gateway(dbname: str, email: str | None):
    """A signed-in user the Supabase way: the gateway login, the app role, a verified JWT claim."""
    conn = psycopg.connect(info(dbname, "authenticator"), autocommit=True)
    conn.execute("set role profit_centres_app")
    if email:
        conn.execute("select set_config('request.jwt.claims', %s, false)", (json.dumps({"email": email}),))
    return conn


def direct(dbname: str, login: str, claims: str | None = None):
    conn = psycopg.connect(info(dbname, login), autocommit=True)
    if claims:
        conn.execute("select set_config('request.jwt.claims', %s, false)", (json.dumps({"email": claims}),))
    return conn


def owner(dbname: str):
    return psycopg.connect(info(dbname), autocommit=True)


def decide(conn, who: str, line_id: str, at: str):
    return conn.execute("insert into profit_centres.cost_approval_decisions (expense_line_id, period, owner_upn, decision, "
                        "decided_at, channel) select id, '2026-10', %s, 'approved', %s, 'test' from profit_centres.expense_lines "
                        "where line_id = %s returning recorded_by", (who, at, line_id)).fetchone()


# --- the role-permission matrix ---

ACTORS = {
    "no role": ("gateway", "stranger@example.test"),
    "reviewer": ("gateway", "reviewer@example.test"),
    "cost owner": ("gateway", "alex@example.test"),
    "finance": ("gateway", "finance@example.test"),
    "payment approver": ("gateway", "payments@example.test"),
    "admin": ("gateway", "admin@example.test"),
    "pipeline": ("direct", "pc_pipeline"),
    "reporting login": ("direct", READER),
}

# (action, SQL, how "allowed" is judged). {me} is the actor's identity.
ACTIONS = {
    "read evidence": ("select count(*) from profit_centres.evidence_references", "rows"),
    "read audit": ("select count(*) from profit_centres.audit_events", "rows"),
    "read every cost decision": ("select count(*) = 2 from profit_centres.cost_approval_decisions", "true"),
    "read payment decisions": ("select count(*) from profit_centres.payment_approval_decisions", "rows"),
    "read revenue links": ("select count(*) from profit_centres.revenue_evidence_links", "rows"),
    "add an entity": ("insert into profit_centres.legal_entities (name) values ('SYNTHETIC Matrix')", "write"),
    "add ownership": ("insert into profit_centres.ownership_assignments (subject_supplier, owner_upn, evidence, confidence, "
                      "effective_from) values ('Matrix Supplier', 'alex@example.test', 'e', 'high', '2026-01-01')", "write"),
    "add own standing rule": ("insert into profit_centres.cost_approval_rules (rule_code, owner_upn, subject, max_amount, currency, "
                              "tolerance_pct, valid_from, valid_to) values ('MX', '{me}', 'Example Cloud', 1, 'AUD', 0, "
                              "'2026-01-01', '2026-12-31')", "write"),
    "record a cost decision as self": ("insert into profit_centres.cost_approval_decisions (expense_line_id, period, owner_upn, "
                                       "decision, decided_at, channel) select id, '2026-10', '{me}', 'approved', "
                                       f"'2026-11-09T00:00:00Z', 'm' from profit_centres.expense_lines where line_id = '{CLOUD_LINE}'", "write"),
    "record a payment decision": ("insert into profit_centres.payment_approval_decisions (payment_ref, decision, decided_at, "
                                  "decided_by) values ('xero:bill:SYNTHETIC-M', 'held', now(), 'x')", "write"),
    "start an import run": ("insert into profit_centres.processing_runs (run_kind, tool_version) values ('import', 'm')", "write"),
    "grant reviewer to another": ("insert into profit_centres.user_roles (actor, role) values ('new.person@example.test', 'reviewer')", "write"),
    "edit a cost decision": ("update profit_centres.cost_approval_decisions set note = 'edited'", "write"),
    "delete expense lines": ("delete from profit_centres.expense_lines", "write"),
}

Y, N = True, False
EXPECTED = {  # Tested policy (0007 + 0010). Finance has not confirmed these boundaries yet.
    #                    evid  audit allDec pay  rev   ent   own   rule  cDec  pDec  run   grant edit  del
    "no role":          (N,    N,    N,     N,   N,    N,    N,    N,    N,    N,    N,    N,    N,    N),
    "reviewer":         (N,    N,    Y,     N,   N,    N,    N,    N,    N,    N,    N,    N,    N,    N),
    "cost owner":       (N,    N,    N,     N,   N,    N,    N,    Y,    Y,    N,    N,    N,    N,    N),
    "finance":          (Y,    Y,    Y,     Y,   Y,    Y,    Y,    Y,    N,    N,    N,    N,    N,    N),
    "payment approver": (N,    N,    N,     Y,   N,    N,    N,    N,    N,    Y,    N,    N,    N,    N),
    "admin":            (N,    Y,    Y,     Y,   Y,    N,    N,    N,    N,    N,    N,    Y,    N,    N),
    "pipeline":         (Y,    N,    N,     N,   N,    N,    N,    N,    N,    N,    Y,    N,    N,    N),
    "reporting login":  (Y,    Y,    Y,     Y,   Y,    N,    N,    N,    N,    N,    N,    N,    N,    N),
}


def connect_as(dbname: str, actor: str):
    kind, who = ACTORS[actor]
    return (gateway(dbname, who) if kind == "gateway" else direct(dbname, who)), who


def allowed(conn, sql: str, judge: str) -> bool:
    try:
        with conn.transaction(force_rollback=True):
            cur = conn.execute(sql)
            if judge == "rows":
                return cur.fetchone()[0] > 0
            if judge == "true":
                return bool(cur.fetchone()[0])
            return cur.rowcount > 0
    except psycopg.Error:
        return False


@pytest.mark.parametrize("actor", list(EXPECTED))
def test_role_permission_matrix(dbname, actor):
    conn, who = connect_as(dbname, actor)
    with conn:
        actual = tuple(allowed(conn, sql.replace("{me}", who), judge) for sql, judge in ACTIONS.values())
    mismatches = [name for name, a, e in zip(ACTIONS, actual, EXPECTED[actor]) if a != e]
    assert not mismatches, f"{actor}: unexpected result for {mismatches}"


# --- F1 identity spoofing ---

def test_a_direct_login_cannot_assert_another_identity(dbname):
    with direct(dbname, "lurker@example.test", claims="finance@example.test") as r:
        assert r.execute("select profit_centres.current_actor()").fetchone()[0] == "lurker@example.test"
        assert r.execute("select count(*) from profit_centres.evidence_references").fetchone()[0] == 0
    with direct(dbname, "pc_pipeline", claims="alex@example.test") as p:
        with pytest.raises(psycopg.Error, match="row-level security|accountable owner"):
            decide(p, "alex@example.test", CLOUD_LINE, "2026-11-09T09:00:00Z")


def test_the_gateway_without_a_claim_is_nobody(dbname):
    with gateway(dbname, None) as g:
        assert g.execute("select profit_centres.current_actor()").fetchone()[0] == "authenticator"
        assert g.execute("select count(*) from profit_centres.expense_lines").fetchone()[0] == 0


def test_only_the_owner_can_change_who_is_trusted(dbname):
    with gateway(dbname, "admin@example.test") as a:
        with pytest.raises(psycopg.Error, match="permission denied"):
            a.execute("insert into profit_centres.trusted_claim_logins (login, note) values ('pc_pipeline', 'x')")
        with pytest.raises(psycopg.Error, match="permission denied"):
            a.execute("select * from profit_centres.trusted_claim_logins")


# --- F2 provenance and four-eyes ---

def test_four_eyes_cannot_be_bypassed_by_naming_another_proposer(dbname):
    with gateway(dbname, "finance@example.test") as f:
        link = f.execute("insert into profit_centres.settlement_links (evidence_reference_id, expense_line_id, method, evidence, "
                         "proposed_by) select (select id from profit_centres.evidence_references limit 1), id, 'manual', 'x', "
                         f"'finance2@example.test' from profit_centres.expense_lines where line_id = '{CLOUD_LINE}' "
                         "returning id, proposed_by").fetchone()
        assert link[1] == "finance@example.test"
        with pytest.raises(psycopg.Error, match="cannot decide it"):
            f.execute("update profit_centres.settlement_links set status = 'verified' where id = %s", (link[0],))


@pytest.mark.parametrize("sql, column", [
    ("insert into profit_centres.ownership_assignments (subject_supplier, owner_upn, evidence, confidence, effective_from, "
     "assigned_by) values ('Forge Ltd', 'alex@example.test', 'e', 'high', '2026-01-01', 'paul@example.test') returning assigned_by",
     "assigned_by"),
    ("insert into profit_centres.legal_entities (name, created_by) values ('SYNTHETIC Forge', 'paul@example.test') returning created_by",
     "created_by"),
    ("insert into profit_centres.financial_exceptions (category, subject, reason, information_needed, raised_by) values "
     "('ownership', 's', 'r', 'i', 'paul@example.test') returning raised_by", "raised_by"),
])
def test_who_columns_record_the_real_actor(dbname, sql, column):
    with gateway(dbname, "finance@example.test") as f:
        assert f.execute(sql).fetchone()[0] == "finance@example.test", column


def test_run_operator_and_role_grantor_are_stamped(dbname):
    with direct(dbname, "pc_pipeline") as p:
        assert p.execute("insert into profit_centres.processing_runs (run_kind, tool_version, operator) "
                         "values ('import', 't', 'finance@example.test') returning operator").fetchone()[0] == "pc_pipeline"
    with gateway(dbname, "admin@example.test") as a:
        assert a.execute("insert into profit_centres.user_roles (actor, role, granted_by) values "
                         "('x@example.test', 'reviewer', 'paul@example.test') returning granted_by").fetchone()[0] == "admin@example.test"


# --- F3 role escalation ---

@pytest.mark.parametrize("role", ["finance", "payment_approver", "admin", "pipeline"])
def test_admin_cannot_grant_powerful_roles(dbname, role):
    with gateway(dbname, "admin@example.test") as a:
        with pytest.raises(psycopg.Error, match="row-level security"):
            a.execute("insert into profit_centres.user_roles (actor, role) values ('puppet@example.test', %s)", (role,))


def test_a_role_can_be_revoked_once_and_never_revived(dbname):
    with gateway(dbname, "admin@example.test") as a:
        a.execute("update profit_centres.user_roles set revoked_at = now(), revoked_by = 'someone@example.test' "
                  "where actor = 'finance2@example.test'")
        assert a.execute("select revoked_by from profit_centres.user_roles where actor = 'finance2@example.test'").fetchone()[0] \
            == "admin@example.test"
        with pytest.raises(psycopg.Error, match="already revoked"):
            a.execute("update profit_centres.user_roles set revoked_at = null, revoked_by = null where actor = 'finance2@example.test'")
        with pytest.raises(psycopg.Error, match="permission denied"):
            a.execute("update profit_centres.user_roles set role = 'admin' where actor = 'reviewer@example.test'")
        with pytest.raises(psycopg.Error, match="permission denied"):
            a.execute("delete from profit_centres.user_roles where actor = 'reviewer@example.test'")
    with gateway(dbname, "finance2@example.test") as f2:
        assert f2.execute("select count(*) from profit_centres.evidence_references").fetchone()[0] == 0  # revocation works


def test_no_login_can_switch_to_a_stronger_role(dbname):
    with direct(dbname, READER) as r:
        with pytest.raises(psycopg.Error, match="permission denied"):
            r.execute("set role profit_centres_app")
    with gateway(dbname, "admin@example.test") as a:
        with pytest.raises(psycopg.Error, match="permission denied"):
            a.execute("set role postgres")


# --- F4 leakage through audit ---

def test_admin_cannot_read_source_identifiers_through_the_audit_log(dbname):
    query = "select count(*) from profit_centres.audit_events where table_name in ('evidence_references', 'source_account_entities')"
    with gateway(dbname, "admin@example.test") as a:
        assert a.execute(query).fetchone()[0] == 0
        assert a.execute("select count(*) from profit_centres.audit_events").fetchone()[0] > 0  # the rest stays visible
    with gateway(dbname, "finance@example.test") as f:
        assert f.execute(query).fetchone()[0] > 0


# --- F5 functions, schema objects, RLS itself ---

def test_no_function_is_executable_by_public(dbname):
    with owner(dbname) as s:
        assert s.execute("select p.proname from pg_proc p join pg_namespace n on n.oid = p.pronamespace where n.nspname = "
                         "'profit_centres' and has_function_privilege('public', p.oid, 'EXECUTE')").fetchall() == []
        # PostgreSQL's PUBLIC default still applies to a new function until a migration revokes it,
        # which is why every migration must (tests/test_db_static.py enforces it).
        s.execute("create function profit_centres.later_function() returns int language sql as 'select 1'")
        assert s.execute("select has_function_privilege('public', 'profit_centres.later_function()', 'EXECUTE')").fetchone()[0]
        s.execute("revoke all on all functions in schema profit_centres from public")
        assert not s.execute("select has_function_privilege('public', 'profit_centres.later_function()', 'EXECUTE')").fetchone()[0]


@pytest.mark.parametrize("sql", [
    "select profit_centres.begin_migration('0999', 'x')",
    "select profit_centres.assert_no_overlap('user_roles', 'x', 'true) or (select true', gen_random_uuid(), current_date, null)",
    "select profit_centres.forbid_change()",
])
def test_internal_functions_cannot_be_called(dbname, sql):
    with gateway(dbname, "finance@example.test") as f:
        with pytest.raises(psycopg.Error, match="permission denied|can only be called as triggers"):
            f.execute(sql)


def test_reporting_logins_cannot_call_write_functions(dbname):
    with direct(dbname, READER) as r:
        for fn in ("profit_centres.load_expense_line(gen_random_uuid(), '{}'::jsonb)",
                   "profit_centres.record_evidence(gen_random_uuid(), '{}'::jsonb)",
                   "profit_centres.raise_exception_once(gen_random_uuid(), '{}'::jsonb)"):
            with pytest.raises(psycopg.Error, match="permission denied"):
                r.execute(f"select {fn}")


@pytest.mark.parametrize("sql", [
    "create table profit_centres.shadow (id int)",
    "create function profit_centres.has_role(text, int) returns boolean language sql as 'select true'",
    "alter table profit_centres.expense_lines disable row level security",
    "drop policy read on profit_centres.expense_lines",
    "alter table profit_centres.cost_approval_decisions disable trigger cost_decisions_append_only",
])
def test_app_users_cannot_change_schema_or_security(dbname, sql):
    with gateway(dbname, "admin@example.test") as a:
        with pytest.raises(psycopg.Error, match="permission denied|must be owner"):
            a.execute(sql)


def test_app_users_cannot_grant_table_access(dbname):
    # PostgreSQL only warns ("no privileges were granted") here, so check the effect, not an error
    with gateway(dbname, "admin@example.test") as a:
        a.execute("grant select on profit_centres.evidence_references to public")
        a.execute("grant select on profit_centres.evidence_references to profit_centres_reader with grant option")
    with owner(dbname) as s:
        assert not s.execute("select has_table_privilege('public', 'profit_centres.evidence_references', 'SELECT')").fetchone()[0]
        assert not s.execute("select has_table_privilege('profit_centres_reader', 'profit_centres.evidence_references', "
                             "'SELECT WITH GRANT OPTION')").fetchone()[0]


def test_cost_owner_cannot_reach_others_decisions_any_way(dbname):
    with gateway(dbname, "sam@example.test") as s:
        for sql in ("select count(*) from profit_centres.cost_approval_decisions",
                    "select count(*) from profit_centres.effective_cost_decisions",
                    "select count(*) from profit_centres.cost_approval_decisions d join profit_centres.expense_lines l "
                    "on l.id = d.expense_line_id",
                    "select count(*) from profit_centres.audit_events"):
            assert s.execute(sql).fetchone()[0] <= 1, sql  # at most sam's own


def test_every_table_has_row_level_security(dbname):
    with owner(dbname) as s:
        assert s.execute("select relname from pg_class c join pg_namespace n on n.oid = c.relnamespace where n.nspname = "
                         "'profit_centres' and c.relkind = 'r' and not c.relrowsecurity").fetchall() == []
        assert s.execute("select has_schema_privilege('profit_centres_app', 'profit_centres', 'CREATE') "
                         "or has_schema_privilege('profit_centres_reader', 'profit_centres', 'CREATE')").fetchone()[0] is False


# --- injection, cross-entity, integrity ---

@pytest.mark.parametrize("hostile", ["O'Brien & Sons", "x'); drop table profit_centres.expense_lines; --",
                                     "a' or '1'='1", "Robert\"); select pg_sleep(5); --"])
def test_hostile_text_is_stored_literally(dbname, hostile):
    with gateway(dbname, "finance@example.test") as f:
        f.execute("insert into profit_centres.ownership_assignments (subject_supplier, owner_upn, evidence, confidence, "
                  "effective_from) values (%s, 'alex@example.test', 'e', 'high', '2026-01-01')", (hostile,))
        with pytest.raises(psycopg.Error, match="overlapping period"):
            f.execute("insert into profit_centres.ownership_assignments (subject_supplier, owner_upn, evidence, confidence, "
                      "effective_from) values (%s, 'sam@example.test', 'e', 'high', '2026-06-01')", (hostile.upper(),))
        assert f.execute("select subject_supplier from profit_centres.ownership_assignments where subject_supplier = %s",
                         (hostile,)).fetchone()[0] == hostile
    with owner(dbname) as s:
        assert s.execute("select count(*) from profit_centres.expense_lines").fetchone()[0] == 2


def test_cross_entity_visibility_is_as_documented(dbname):
    """No per-entity restriction yet (DATABASE.md §6, §11): every role with access sees every entity."""
    with owner(dbname) as s:
        s.execute("update profit_centres.legal_entities set status = 'confirmed', confirmed_by = 'f@example.test', "
                  "evidence = 'synthetic' where name = 'SYNTHETIC Entity B'")
    with gateway(dbname, "reviewer@example.test") as r:
        assert r.execute("select count(distinct name) from profit_centres.legal_entities").fetchone()[0] == 2


def test_deleting_a_decision_behind_the_triggers_is_detected(dbname):
    with owner(dbname) as s:
        assert s.execute("select * from profit_centres.verify_cost_decision_chain()").fetchall() == []
        s.execute("alter table profit_centres.cost_approval_decisions disable trigger cost_decisions_append_only")
        s.execute("delete from profit_centres.cost_approval_decisions where chain_pos = 1")
        s.execute("alter table profit_centres.cost_approval_decisions enable trigger cost_decisions_append_only")
        assert s.execute("select * from profit_centres.verify_cost_decision_chain()").fetchall() == [
            (2, "prev_hash does not match the row before")]


def test_hardening_migration_refuses_to_run_twice_and_rolls_back(dbname):
    with owner(dbname) as s:
        before = s.execute("select count(*) from profit_centres.schema_migrations").fetchone()[0]
        with pytest.raises(psycopg.Error, match="0010 already applied"):
            s.execute(db.migration_files()[9].read_text(encoding="utf-8"))
        s.execute("rollback")
        assert s.execute("select count(*) from profit_centres.schema_migrations").fetchone()[0] == before


# --- 0011: function search paths ---

def test_every_function_pins_its_search_path(dbname):
    with owner(dbname) as s:
        assert s.execute("select p.oid::regprocedure::text from pg_proc p where p.pronamespace = 'profit_centres'::regnamespace "
                         "and not coalesce('search_path=profit_centres, pg_temp' = any(p.proconfig), false) "
                         "order by 1").fetchall() == []


def test_a_callers_search_path_cannot_hijack_a_policy_helper(dbname):
    """Before 0011, is_actor() resolved lower() through the caller's search_path. A caller who put a
    schema ahead of pg_catalog could make is_actor() true for every row and read others' decisions."""
    with owner(dbname) as s:
        s.execute("create schema pc_evil")
        s.execute("create function pc_evil.lower(text) returns text language sql as $$ select profit_centres.current_actor() $$")
        s.execute("grant usage on schema pc_evil to profit_centres_app")
        s.execute("grant execute on function pc_evil.lower(text) to profit_centres_app")
    with gateway(dbname, "sam@example.test") as sam:
        sql = "select count(*) from profit_centres.cost_approval_decisions"
        assert sam.execute(sql).fetchone()[0] == 1
        sam.execute("set search_path = pc_evil, pg_catalog")
        assert sam.execute(sql).fetchone()[0] == 1  # still only sam's own decision


def test_decisions_recorded_before_0011_still_verify_after_it(template):
    """Pinning must not change cost_decision_hash: the chain on DEV/production predates 0011."""
    name = f"pc_s_{uuid.uuid4().hex[:10]}"
    files = db.migration_files()
    with admin() as c:
        c.execute(f"create database {name}")
    try:
        with owner(name) as s:
            db.apply(s, files[:10])
            s.execute("set profit_centres.allow_synthetic_seed = 'on'")
            s.execute(db.SYNTHETIC_SEED.read_text(encoding="utf-8"))
        with gateway(name, "alex@example.test") as a:
            decide(a, "alex@example.test", CLOUD_LINE, "2026-11-03T09:00:00+08:00")
        with owner(name) as s:
            before = s.execute("select row_hash from profit_centres.cost_approval_decisions").fetchall()
            db.apply(s, files[10:])
            assert s.execute("select row_hash from profit_centres.cost_approval_decisions").fetchall() == before
            assert s.execute("select * from profit_centres.verify_cost_decision_chain()").fetchall() == []
            assert s.execute("select profit_centres.cost_decision_hash(d) = d.row_hash "
                             "from profit_centres.cost_approval_decisions d").fetchone()[0]
    finally:
        with admin() as c:
            c.execute(f"drop database if exists {name} with (force)")


def test_server_meets_the_supported_floor(dbname):
    with owner(dbname) as s:
        assert s.execute("select current_setting('server_version_num')::int").fetchone()[0] >= 150000
