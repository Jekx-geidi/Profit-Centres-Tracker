"""Phase 1.6B end to end against a disposable PostgreSQL (docs/AUTH.md). Synthetic data only.

Real signed tokens (throwaway keys) → TokenVerifier → identity_links (0012) → gateway login →
read-only, RLS-scoped session → the shared operations, through the API and MCP adapters.
"""

from __future__ import annotations

import io
import json
import os
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

URL = os.environ.get("PROFIT_CENTRES_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="PROFIT_CENTRES_TEST_DATABASE_URL not set: database integration tests not run")
psycopg = pytest.importorskip("psycopg") if URL else None
pytest.importorskip("jwt")

import auth_tokens_helper as t  # noqa: E402
from profit_centres import db  # noqa: E402
from profit_centres.auth.authz import AccessDenied  # noqa: E402
from profit_centres.auth.session import SessionRefused, UnknownIdentity, caller_session  # noqa: E402
from profit_centres.auth.tokens import TokenError  # noqa: E402
from profit_centres.server.http_api import make_app, make_http_server  # noqa: E402
from profit_centres.server.mcp_stdio import McpServer  # noqa: E402
from profit_centres.server.service import BadRequest, ReadService  # noqa: E402

LINKS = {  # token subject → actor (synthetic seed roles: alex, sam cost owners; finance; reviewer; payments)
    "sub-alex": "alex@example.test", "sub-sam": "sam@example.test", "sub-finance": "finance@example.test",
    "sub-reviewer": "reviewer@example.test", "sub-payments": "payments@example.test",
    "sub-norole": "nobody@example.test", "sub-leaver": "finance2@example.test",
}
GATEWAY, UNTRUSTED, INHERITING = "pc_api", "pc_api_untrusted", "pc_api_inherit"
LEAKY, WRITER = "pc_api_leaky", "pc_api_writer"  # NOINHERIT, but a 16+ inheriting grant / the write role
ROLLBACK_0012 = db.MIGRATIONS.parent / "rollback" / "0012_identity_links.sql"


def info(dbname: str, user: str | None = None) -> str:
    return psycopg.conninfo.make_conninfo(URL, dbname=dbname, **({"user": user} if user else {}))


def admin():
    return psycopg.connect(URL, autocommit=True)


@pytest.fixture(scope="session")
def template():
    name = f"pc_atpl_{uuid.uuid4().hex[:10]}"
    with admin() as c:
        c.execute(f"create database {name}")
    with psycopg.connect(info(name), autocommit=True) as c:
        db.apply(c, db.migration_files())
        for login, extra in ((GATEWAY, "noinherit"), (UNTRUSTED, "noinherit"), (INHERITING, "inherit"),
                             (LEAKY, "noinherit"), (WRITER, "noinherit"), ("authenticator", "noinherit")):
            c.execute(f"do $$ begin if not exists (select 1 from pg_roles where rolname = '{login}') then "
                      f"create role {login} login {extra}; end if; end $$")
        for login in (GATEWAY, UNTRUSTED, INHERITING, LEAKY, WRITER):
            c.execute(f"grant profit_centres_gateway, profit_centres_reader to {login}")
        if c.info.server_version >= 160000:
            c.execute(f"grant profit_centres_reader to {LEAKY} with inherit true")
        c.execute(f"grant profit_centres_app to authenticator, {WRITER}")
        c.execute("insert into profit_centres.trusted_claim_logins (login, note) values (%s, 'test API gateway'), "
                  "(%s, 'test inheriting gateway'), (%s, 'test leaky gateway'), (%s, 'test writer gateway')",
                  (GATEWAY, INHERITING, LEAKY, WRITER))
        c.execute("set profit_centres.allow_synthetic_seed = 'on'")
        c.execute(db.SYNTHETIC_SEED.read_text(encoding="utf-8"))
        for subject, actor in LINKS.items():
            c.execute("insert into profit_centres.identity_links (issuer, subject, actor, note) values (%s, %s, %s, 'test')",
                      (t.ISSUER, subject, actor))
        c.execute("update profit_centres.identity_links set revoked_at = now() where subject = 'sub-leaver'")
    yield name
    with admin() as c:
        c.execute(f"drop database if exists {name} with (force)")


@pytest.fixture
def dbname(template):
    name = f"pc_a_{uuid.uuid4().hex[:10]}"
    with admin() as c:
        c.execute(f"create database {name} template {template}")
    yield name
    with admin() as c:
        c.execute(f"drop database if exists {name} with (force)")


def service(dbname: str, login: str = GATEWAY) -> ReadService:
    return ReadService(verifier=t.verifier(), connect=lambda: psycopg.connect(info(dbname, login)))


def owner(dbname: str):
    return psycopg.connect(info(dbname), autocommit=True)


# --- identity: who you are comes from the link, never from the token's email or the client ---

def test_the_actor_comes_from_the_identity_link_not_the_email_claim(dbname):
    token = t.mint("sub-alex", email="finance@example.test", preferred_username="admin@example.test")
    me = service(dbname).call(token, "whoami")
    assert me["actor"] == "alex@example.test" and me["roles"] == ["cost_owner"]


def test_an_unlinked_or_revoked_identity_is_refused(dbname):
    for subject in ("sub-stranger", "sub-leaver"):
        with pytest.raises(UnknownIdentity):
            service(dbname).call(t.mint(subject), "whoami")


def test_the_same_subject_from_another_issuer_is_not_the_same_person(dbname):
    other = service(dbname)
    other.verifier = t.verifier(issuer="https://other-idp.example.test/v2.0")
    with pytest.raises(UnknownIdentity):
        other.call(t.mint("sub-finance", iss="https://other-idp.example.test/v2.0"), "whoami")


def test_a_bad_token_reads_nothing(dbname):
    opened = []
    svc = ReadService(verifier=t.verifier(), connect=lambda: opened.append(1) or psycopg.connect(info(dbname, GATEWAY)))
    with pytest.raises(TokenError):
        svc.call(t.mint("sub-finance", aud="api://someone-else"), "expense_summary", {"period": "2026-10"})
    assert opened == []  # refused before any connection


# --- authorization: capability first, then RLS ---

def test_capabilities_are_enforced_per_role(dbname):
    svc = service(dbname)
    assert svc.call(t.mint("sub-norole"), "whoami")["roles"] == []
    with pytest.raises(AccessDenied):
        svc.call(t.mint("sub-norole"), "expense_summary", {"period": "2026-10"})
    with pytest.raises(AccessDenied):
        svc.call(t.mint("sub-finance"), "my_pending_decisions", {"period": "2026-10"})
    summary = svc.call(t.mint("sub-reviewer"), "expense_summary", {"period": "2026-10"})
    assert summary["totals"] == [{"currency": "AUD", "amount": "1650.00", "lines": 2}]


def test_a_cost_owner_sees_only_their_own_pending_lines(dbname):
    svc = service(dbname)
    alex = svc.call(t.mint("sub-alex"), "my_pending_decisions", {"period": "2026-10"})
    sam = svc.call(t.mint("sub-sam"), "my_pending_decisions", {"period": "2026-10"})
    assert [l["line_id"] for l in alex["lines"]] == ["el_410293ea3b3a56f2"] and alex["owner"] == "alex@example.test"
    assert [l["line_id"] for l in sam["lines"]] == ["el_ccd603c7c53712c5"] and sam["owner"] == "sam@example.test"
    with pytest.raises(BadRequest, match="unknown argument"):
        svc.call(t.mint("sub-sam"), "my_pending_decisions", {"period": "2026-10", "actor": "alex@example.test"})


def test_revoking_a_role_or_a_link_takes_effect_on_the_next_call(dbname):
    svc, token = service(dbname), t.mint("sub-reviewer")
    assert svc.call(token, "expense_summary", {"period": "2026-10"})
    with owner(dbname) as s:
        s.execute("update profit_centres.user_roles set revoked_at = now(), revoked_by = 'x' "
                  "where actor = 'reviewer@example.test'")
    with pytest.raises(AccessDenied):
        svc.call(token, "expense_summary", {"period": "2026-10"})  # same, still-valid token
    with owner(dbname) as s:
        s.execute("update profit_centres.identity_links set revoked_at = now() where subject = 'sub-reviewer'")
    with pytest.raises(UnknownIdentity):
        svc.call(token, "whoami")


# --- the gateway login and the session ---

def test_an_untrusted_gateway_login_fails_closed(dbname):
    with pytest.raises(SessionRefused) as raised:
        service(dbname, UNTRUSTED).call(t.mint("sub-finance"), "whoami")
    assert "not trusted" in raised.value.reason and str(raised.value) == "service unavailable"


def test_privileged_or_inheriting_logins_are_refused(dbname):
    for login in (None, INHERITING):  # None: the owner/superuser from the test URL
        svc = ReadService(verifier=t.verifier(), connect=lambda login=login: psycopg.connect(info(dbname, login)))
        with pytest.raises(SessionRefused):
            svc.call(t.mint("sub-finance"), "whoami")


def test_a_login_that_could_write_or_already_holds_privileges_is_refused(dbname):
    with pytest.raises(SessionRefused) as raised:
        service(dbname, WRITER).call(t.mint("sub-finance"), "whoami")
    assert "write role" in raised.value.reason
    with owner(dbname) as s:
        if s.info.server_version < 160000:
            pytest.skip("per-grant INHERIT needs PostgreSQL 16+")
    with pytest.raises(SessionRefused) as raised:  # rolinherit is false; the grant itself inherits
        service(dbname, LEAKY).call(t.mint("sub-finance"), "whoami")
    assert "NOINHERIT" in raised.value.reason


def test_a_request_runs_on_one_consistent_snapshot_with_a_time_limit(dbname):
    principal = t.verifier().verify(t.mint("sub-reviewer"))
    with caller_session(lambda: psycopg.connect(info(dbname, GATEWAY)), principal) as (c, who):
        settings = [c.execute(f"show {name}").fetchone()[0]
                    for name in ("transaction_isolation", "transaction_read_only", "statement_timeout")]
        assert settings == ["repeatable read", "on", "15s"]
        before = c.execute("select count(*) from profit_centres.expense_lines").fetchone()[0]
        with owner(dbname) as s:  # committed while the request is still running
            s.execute("update profit_centres.user_roles set revoked_at = now(), revoked_by = 'x' "
                      "where actor = 'reviewer@example.test'")
        assert c.execute("select count(*) from profit_centres.expense_lines").fetchone()[0] == before > 0
        assert who.roles == frozenset({"reviewer"})
    with pytest.raises(AccessDenied):  # the next request sees the revocation
        service(dbname).call(t.mint("sub-reviewer"), "expense_summary", {"period": "2026-10"})


def test_concurrent_requests_never_mix_identities_or_rows(dbname):
    svc = service(dbname)
    active = {s: a for s, a in LINKS.items() if s != "sub-leaver"}

    def whoami(subject):
        return subject, svc.call(t.mint(subject), "whoami")["actor"]

    def pending(subject):
        result = svc.call(t.mint(subject), "my_pending_decisions", {"period": "2026-10"})
        return subject, result["owner"], [line["line_id"] for line in result["lines"]]

    with ThreadPoolExecutor(max_workers=8) as pool:
        who = list(pool.map(whoami, [s for s in active for _ in range(5)]))
        lines = list(pool.map(pending, ["sub-alex", "sub-sam"] * 10))
    assert len(who) == 5 * len(active) and all(active[s] == actor for s, actor in who)
    expected = {"sub-alex": ("alex@example.test", ["el_410293ea3b3a56f2"]),
                "sub-sam": ("sam@example.test", ["el_ccd603c7c53712c5"])}
    assert all(expected[s] == (o, ids) for s, o, ids in lines)


def test_the_session_is_read_only_and_leaves_nothing_on_the_connection(dbname):
    conn = psycopg.connect(info(dbname, GATEWAY))
    close = conn.close
    conn.close = lambda: None  # keep it open to look at it afterwards
    try:
        with caller_session(lambda: conn, t.verifier().verify(t.mint("sub-finance"))) as (c, who):
            assert who.actor == "finance@example.test" and who.roles == frozenset({"finance"})
            with pytest.raises((psycopg.errors.ReadOnlySqlTransaction, psycopg.errors.InsufficientPrivilege)):
                c.execute("insert into profit_centres.legal_entities (name) values ('SYNTHETIC write attempt')")
    except psycopg.errors.InFailedSqlTransaction:
        pass
    try:
        assert conn.execute("select current_user, coalesce(current_setting('request.jwt.claims', true), '')").fetchone() == (GATEWAY, "")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):  # outside a request the gateway holds nothing
            conn.execute("select profit_centres.current_actor()")
    finally:
        close()


def test_the_gateway_cannot_assert_an_identity_by_itself_or_read_links(dbname):
    with psycopg.connect(info(dbname, GATEWAY), autocommit=True) as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("select * from profit_centres.expense_lines")  # NOINHERIT: no privilege until a role is set
        c.execute("set role profit_centres_reader")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("select * from profit_centres.identity_links")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("select profit_centres.resolve_identity('x', 'y')")  # gateway role only
        c.execute("reset role")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            c.execute("set role profit_centres_app")  # never granted: no write path


# --- identity_links is immutable ---

def test_identity_links_are_owner_only_and_revocable_once(dbname):
    with owner(dbname) as s:
        row = s.execute("select id, created_by from profit_centres.identity_links where subject = 'sub-alex'").fetchone()
        assert row[1] == "postgres"  # stamped by the database
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            s.execute("update profit_centres.identity_links set actor = 'finance@example.test' where id = %s", (row[0],))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            s.execute("delete from profit_centres.identity_links where id = %s", (row[0],))
        s.execute("update profit_centres.identity_links set revoked_at = now() where id = %s", (row[0],))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            s.execute("update profit_centres.identity_links set revoked_at = null, revoked_by = null where id = %s", (row[0],))
        with pytest.raises(psycopg.errors.UniqueViolation):
            s.execute("insert into profit_centres.identity_links (issuer, subject, actor, note) "
                      "values (%s, 'sub-sam', 'finance@example.test', 'second active link')", (t.ISSUER,))
        audited = s.execute("select count(*) from profit_centres.audit_events where table_name = 'identity_links'").fetchone()[0]
        assert audited >= len(LINKS) + 1
    for role in ("profit_centres_app", "profit_centres_reader", "authenticated"):
        with owner(dbname) as s:
            exists = s.execute("select 1 from pg_roles where rolname = %s", (role,)).fetchone()
            if exists:
                assert not s.execute("select has_table_privilege(%s, 'profit_centres.identity_links', 'select')", (role,)).fetchone()[0]
                assert not s.execute("select has_function_privilege(%s, 'profit_centres.resolve_identity(text,text)', 'execute')",
                                     (role,)).fetchone()[0]


# --- the same path through the HTTP API and MCP ---

def test_http_and_mcp_share_the_same_authorization(dbname):
    svc = service(dbname)
    app = make_app(svc)

    def get(path, token, query="period=2026-10"):
        captured = {}
        environ = {"REQUEST_METHOD": "GET", "PATH_INFO": path, "QUERY_STRING": query,
                   "HTTP_AUTHORIZATION": f"Bearer {token}"}
        body = b"".join(app(environ, lambda status, headers: captured.update(status=status)))
        return int(captured["status"][:3]), json.loads(body)

    assert get("/api/v1/my-pending-decisions", t.mint("sub-sam"))[1]["owner"] == "sam@example.test"
    assert get("/api/v1/my-pending-decisions", t.mint("sub-finance")) == (403, {"error": "forbidden"})
    assert get("/api/v1/whoami", t.mint("sub-stranger"), query="") == (403, {"error": "forbidden"})
    assert get("/api/v1/whoami", "not.a.token", query="anything=1")[0] == 401  # token first, arguments second

    def tool(token, name, arguments):
        out = io.StringIO()
        McpServer(svc, lambda: token).serve(io.StringIO(json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}) + "\n"), out)
        return json.loads(out.getvalue())["result"]

    ok = tool(t.mint("sub-sam"), "my_pending_decisions", {"period": "2026-10"})
    assert ok["isError"] is False and ok["structuredContent"]["owner"] == "sam@example.test"
    denied = tool(t.mint("sub-finance"), "my_pending_decisions", {"period": "2026-10"})
    assert denied["isError"] is True and denied["content"][0]["text"] == "Not permitted for your role."


def test_the_real_http_server_over_a_socket_with_concurrent_clients(dbname):
    server = make_http_server(service(dbname), 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/api/v1"
    NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def get(path, subject=None, method="GET", token=None):
        request = urllib.request.Request(base + path, method=method)
        if subject or token:
            request.add_header("Authorization", f"Bearer {token or t.mint(subject)}")
        try:
            with NO_PROXY.open(request, timeout=30) as response:
                return response.status, dict(response.headers), json.loads(response.read())
        except urllib.error.HTTPError as error:
            return error.code, dict(error.headers), json.loads(error.read())

    try:
        status, headers, body = get("/whoami", "sub-finance")
        assert status == 200 and body["actor"] == "finance@example.test" and headers["Cache-Control"] == "no-store"
        assert get("/expense-summary?period=2026-10", "sub-reviewer")[2]["totals"][0]["amount"] == "1650.00"
        assert get("/exceptions?limit=2", "sub-finance")[0] == 200
        assert get("/my-pending-decisions?period=2026-10", "sub-finance")[:3:2] == (403, {"error": "forbidden"})
        assert get("/whoami", "sub-leaver")[0] == 403
        assert get("/whoami")[0] == 401
        assert get("/whoami", token=t.mint("sub-finance", aud="api://someone-else"))[0] == 401
        assert get("/whoami", "sub-finance", method="POST")[0] == 405
        assert get("/my-pending-decisions?period=2026-10&actor=alex@example.test", "sub-sam")[0] == 400
        with ThreadPoolExecutor(max_workers=6) as pool:
            owners = list(pool.map(lambda s: get("/my-pending-decisions?period=2026-10", s)[2]["owner"],
                                   ["sub-alex", "sub-sam"] * 6))
        assert owners == ["alex@example.test", "sam@example.test"] * 6
    finally:
        server.shutdown()
        server.server_close()


def test_a_full_mcp_session(dbname):
    svc = service(dbname)
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "whoami", "arguments": {}}},
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "expense_summary", "arguments": {"period": "2026-10"}}},
        {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
         "params": {"name": "open_exceptions", "arguments": {"limit": 1}}},
        {"jsonrpc": "2.0", "id": 6, "method": "tools/call",
         "params": {"name": "expense_summary", "arguments": {"period": "2026-10", "role": "admin"}}},
        {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "delete_everything", "arguments": {}}},
    ]
    out = io.StringIO()
    McpServer(svc, lambda: t.mint("sub-finance")).serve(io.StringIO("".join(json.dumps(m) + "\n" for m in messages)), out)
    replies = {r["id"]: r for r in map(json.loads, out.getvalue().splitlines())}
    assert sorted(replies) == [1, 2, 3, 4, 5, 6, 7]  # the notification is not answered
    assert replies[1]["result"]["protocolVersion"] == "2025-06-18"
    assert all(tool["annotations"]["readOnlyHint"] for tool in replies[2]["result"]["tools"])
    assert replies[3]["result"]["structuredContent"]["actor"] == "finance@example.test"
    assert replies[4]["result"]["structuredContent"]["totals"][0]["currency"] == "AUD"
    assert len(replies[5]["result"]["structuredContent"]["exceptions"]) <= 1
    assert replies[6]["result"]["isError"] is True and "unknown argument" in replies[6]["result"]["content"][0]["text"]
    assert replies[7]["error"]["code"] == -32602

    expired = io.StringIO()  # the token is re-read per call: an expired one stops the next call
    McpServer(svc, lambda: t.mint("sub-finance", now=time.time() - 7200, lifetime=600)).serve(
        io.StringIO(json.dumps(messages[3]) + "\n"), expired)
    assert json.loads(expired.getvalue())["result"]["isError"] is True


# --- migration 0012 rollback ---

def test_0012_rolls_back_only_when_no_trusted_gateway_remains_and_reapplies(dbname):
    script = ROLLBACK_0012.read_text(encoding="utf-8")
    with owner(dbname) as s:
        with pytest.raises(psycopg.errors.RaiseException, match="still in trusted_claim_logins"):
            s.execute(script)
        s.execute("rollback")
        assert s.execute("select to_regclass('profit_centres.identity_links')").fetchone()[0] is not None
        audit_before = s.execute("select count(*) from profit_centres.audit_events "
                                 "where table_name = 'identity_links'").fetchone()[0]
        s.execute("delete from profit_centres.trusted_claim_logins where login = any(%s)",
                  ([GATEWAY, INHERITING, LEAKY, WRITER],))
        s.execute(script)
        assert s.execute("select to_regclass('profit_centres.identity_links'), "
                         "to_regprocedure('profit_centres.resolve_identity(text,text)'), "
                         "has_schema_privilege('profit_centres_gateway', 'profit_centres', 'usage'), "
                         "exists (select 1 from profit_centres.schema_migrations where version = '0012')"
                         ).fetchone() == (None, None, False, False)
        assert s.execute("select count(*) from profit_centres.audit_events "
                         "where table_name = 'identity_links'").fetchone()[0] == audit_before  # history kept
        db.apply(s, [db.MIGRATIONS / "0012_identity_links.sql"])
        assert s.execute("select count(*) from profit_centres.identity_links").fetchone()[0] == 0
    with pytest.raises(SessionRefused):  # no trusted gateway: nobody can be resolved until an owner re-adds it
        service(dbname).call(t.mint("sub-finance"), "whoami")
