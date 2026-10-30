"""Authorization, argument validation, HTTP API and MCP protocol (docs/AUTH.md §5, §7). Offline."""

from __future__ import annotations

import io
import json

import pytest

pytest.importorskip("jwt")

from profit_centres.auth.authz import CAPABILITIES, AccessDenied, allowed, require  # noqa: E402
from profit_centres.auth.principal import Caller, VerifiedPrincipal  # noqa: E402
from profit_centres.auth.session import SessionRefused, UnknownIdentity  # noqa: E402
from profit_centres.auth.tokens import TokenError  # noqa: E402
from profit_centres.server import config  # noqa: E402
from profit_centres.server.http_api import make_app, make_http_server  # noqa: E402
from profit_centres.server.mcp_stdio import McpServer  # noqa: E402
from profit_centres.server.service import (  # noqa: E402
    OPERATIONS, BadRequest, Operation, UnknownOperation, register, validate,
)

PRINCIPAL = VerifiedPrincipal("https://login.example.test/v2.0", "sub-x", "api://pc", 2_000_000_000, 1_999_996_400)


def caller(*roles: str) -> Caller:
    return Caller(PRINCIPAL, "x@example.test", frozenset(roles))


# --- authorization ---

EXPECTED = {  # capability → roles allowed (besides "any signed-in" for whoami)
    "read_expense_summary": {"reviewer", "cost_owner", "finance", "payment_approver", "admin"},
    "read_open_exceptions": {"reviewer", "cost_owner", "finance", "payment_approver", "admin"},
    "read_own_pending_decisions": {"cost_owner"},
}


@pytest.mark.parametrize("role", ["reviewer", "cost_owner", "finance", "payment_approver", "admin", "pipeline", "superuser", ""])
def test_capability_matrix(role):
    who = caller(role) if role else caller()
    assert allowed(who, "whoami")
    for capability, roles in EXPECTED.items():
        assert allowed(who, capability) == (role in roles), (role, capability)


def test_default_deny():
    assert not allowed(caller("admin"), "approve_payment")  # unknown capability
    assert not allowed(caller("pipeline"), "read_expense_summary")  # machine role, never interactive
    assert not allowed(caller(), "read_expense_summary")  # linked identity, no role
    with pytest.raises(AccessDenied) as raised:
        require(caller("reviewer"), "read_own_pending_decisions")
    assert str(raised.value) == "forbidden"
    assert set(CAPABILITIES) == {"whoami", *EXPECTED}  # a new capability must be added to this test on purpose


# --- operations and arguments ---

def test_every_operation_is_read_only_refuses_unknown_arguments_and_has_a_known_capability():
    assert set(OPERATIONS) == {"whoami", "expense_summary", "open_exceptions", "my_pending_decisions"}
    for op in OPERATIONS.values():
        assert op.read_only and op.capability in CAPABILITIES
        assert op.parameters["additionalProperties"] is False


def test_write_or_lax_operations_cannot_be_registered():
    handler = lambda conn, who, args: {}  # noqa: E731
    with pytest.raises(ValueError, match="approval"):
        register(Operation("approve_cost", "x", "x", "whoami", {"type": "object", "additionalProperties": False}, handler,
                           read_only=False))
    with pytest.raises(ValueError, match="unknown arguments"):
        register(Operation("lax", "x", "x", "whoami", {"type": "object"}, handler))
    with pytest.raises(ValueError, match="already"):
        register(OPERATIONS["whoami"])
    assert "approve_cost" not in OPERATIONS and "lax" not in OPERATIONS


@pytest.mark.parametrize("name, args, error", [
    ("my_pending_decisions", {"period": "2026-10", "actor": "alex@example.test"}, "unknown argument"),
    ("expense_summary", {"period": "2026-10", "role": "finance"}, "unknown argument"),
    ("expense_summary", {}, "missing argument: period"),
    ("expense_summary", {"period": "2026-13"}, "period must be"),
    ("expense_summary", {"period": "2026-10' or 1=1 --"}, "period must be"),
    ("open_exceptions", {"limit": 0}, "limit must be"),
    ("open_exceptions", {"limit": 101}, "limit must be"),
    ("open_exceptions", {"limit": True}, "limit must be"),
    ("open_exceptions", {"limit": "10"}, "limit must be"),
    ("whoami", ["not", "an", "object"], "must be an object"),
])
def test_arguments_are_validated_strictly(name, args, error):
    with pytest.raises(BadRequest, match=error):
        validate(OPERATIONS[name], args)


def test_defaults_apply():
    assert validate(OPERATIONS["open_exceptions"], None) == {"limit": 50}


# --- a stub service: records calls, raises what it is told to ---

class StubService:
    operations = OPERATIONS

    def __init__(self, outcome=None):
        self.outcome, self.calls = outcome, []

    def call(self, token, name, arguments=None):
        self.calls.append((token, name, arguments))
        if name not in self.operations:
            raise UnknownOperation(name)
        validate(self.operations[name], arguments)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome or {"ok": True}


# --- HTTP API ---

def get(app, path, query="", auth="Bearer a.b.c", method="GET"):
    environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query}
    if auth is not None:
        environ["HTTP_AUTHORIZATION"] = auth
    captured = {}
    body = b"".join(app(environ, lambda status, headers: captured.update(status=status, headers=dict(headers))))
    return int(captured["status"][:3]), captured["headers"], json.loads(body)


def test_http_refuses_without_a_bearer_token_and_never_calls_the_service():
    service = StubService()
    app = make_app(service)
    for auth in (None, "", "Basic dXNlcjpwYXNz", "Bearer", "Bearer a b", "a.b.c"):
        status, headers, body = get(app, "/api/v1/whoami", auth=auth)
        assert status == 401 and body == {"error": "unauthorized"}
        assert headers["WWW-Authenticate"] == 'Bearer realm="profit-centres"'
    assert service.calls == []


@pytest.mark.parametrize("outcome, status, body", [
    (TokenError("expired at 12:00 for sub-alex"), 401, {"error": "invalid_token"}),
    (AccessDenied("read_expense_summary"), 403, {"error": "forbidden"}),
    (UnknownIdentity(), 403, {"error": "forbidden"}),
    (SessionRefused("gateway login not trusted"), 503, {"error": "service_unavailable"}),
    (RuntimeError("password=hunter2 host=db.internal"), 500, {"error": "internal_error"}),
])
def test_http_errors_are_generic(outcome, status, body):
    got_status, headers, got_body = get(make_app(StubService(outcome)), "/api/v1/expense-summary", "period=2026-10")
    assert (got_status, got_body) == (status, body)
    assert "hunter2" not in json.dumps(got_body) and "sub-alex" not in json.dumps(got_body)


def test_http_success_headers_and_routing():
    service = StubService({"actor": "x@example.test"})
    app = make_app(service)
    status, headers, body = get(app, "/api/v1/whoami")
    assert status == 200 and body == {"actor": "x@example.test"}
    assert headers["Cache-Control"] == "no-store" and headers["X-Content-Type-Options"] == "nosniff"
    assert not any(h.lower().startswith("access-control-") for h in headers)  # no CORS
    assert not any(h.lower() == "set-cookie" for h in headers)  # no session cookie
    assert get(app, "/api/v1/exceptions", "limit=5")[0] == 200
    assert service.calls[-1] == ("a.b.c", "open_exceptions", {"limit": 5})
    assert get(app, "/api/v1/nope")[0] == 404
    status, headers, _ = get(app, "/api/v1/whoami", method="POST")
    assert status == 405 and headers["Allow"] == "GET"
    assert get(app, "/api/v1/expense-summary", "period=2026-10&period=2026-09")[0] == 400
    assert get(app, "/api/v1/my-pending-decisions", "period=2026-10&actor=alex@example.test")[0] == 400


def test_the_http_server_binds_to_loopback_only():
    for host in ("0.0.0.0", "::", "10.0.0.5"):
        with pytest.raises(ValueError):
            make_http_server(StubService(), 0, host=host)
    with make_http_server(StubService(), 0) as server:
        assert server.server_address[0] == "127.0.0.1"


@pytest.mark.parametrize("limit", ["²", "١٢", "-5", "5.0", "", "1e2", "999"])
def test_http_odd_integers_are_a_bad_request_not_a_server_error(limit):
    assert get(make_app(StubService()), "/api/v1/exceptions", f"limit={limit}")[0] == 400


# --- MCP ---

def mcp(server, *messages):
    out = io.StringIO()
    server.serve(io.StringIO("".join((m if isinstance(m, str) else json.dumps(m)) + "\n" for m in messages)), out)
    return [json.loads(line) for line in out.getvalue().splitlines()]


def rpc(msg_id, method, params=None):
    return {"jsonrpc": "2.0", "id": msg_id, "method": method, **({"params": params} if params is not None else {})}


def test_mcp_handshake_and_tool_list_are_read_only():
    server = McpServer(StubService(), lambda: "a.b.c")
    init, tools = mcp(server, rpc(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                                   "clientInfo": {"name": "test", "version": "0"}}),
                      {"jsonrpc": "2.0", "method": "notifications/initialized"}, rpc(2, "tools/list"))
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert init["result"]["capabilities"] == {"tools": {"listChanged": False}}
    listed = tools["result"]["tools"]
    assert {t["name"] for t in listed} == set(OPERATIONS)
    for tool in listed:
        assert tool["annotations"]["readOnlyHint"] is True and tool["annotations"]["destructiveHint"] is False
        assert tool["inputSchema"]["additionalProperties"] is False


def test_mcp_negotiates_an_unknown_protocol_version_down_to_its_newest():
    [init] = mcp(McpServer(StubService(), lambda: "a.b.c"), rpc(1, "initialize", {"protocolVersion": "1999-01-01"}))
    assert init["result"]["protocolVersion"] == "2025-06-18"


def test_mcp_tool_calls_pass_the_configured_token_and_report_errors_without_detail():
    service = StubService({"actor": "x@example.test"})
    [ok] = mcp(McpServer(service, lambda: "tok.en.1"), rpc(1, "tools/call", {"name": "whoami", "arguments": {}}))
    assert ok["result"]["isError"] is False and ok["result"]["structuredContent"] == {"actor": "x@example.test"}
    assert service.calls == [("tok.en.1", "whoami", {})]
    for outcome, text in ((TokenError("kid rsa-9 unknown"), "Not signed in"), (AccessDenied("x"), "Not permitted"),
                          (UnknownIdentity(), "Not permitted"), (SessionRefused("db down"), "Service unavailable"),
                          (RuntimeError("secret"), "Internal error")):
        [res] = mcp(McpServer(StubService(outcome), lambda: "a.b.c"), rpc(1, "tools/call", {"name": "whoami"}))
        assert res["result"]["isError"] is True and res["result"]["content"][0]["text"].startswith(text)
        assert "rsa-9" not in json.dumps(res) and "secret" not in json.dumps(res)


def test_mcp_without_a_token_reads_nothing():
    service = StubService()
    [res] = mcp(McpServer(service, lambda: None), rpc(1, "tools/call", {"name": "whoami"}))
    assert res["result"]["isError"] is True and "Not signed in" in res["result"]["content"][0]["text"]
    assert service.calls == []


def test_mcp_protocol_errors():
    server = McpServer(StubService(), lambda: "a.b.c")
    parse, invalid, batch, unknown_method, unknown_tool, bad_params, bad_args = mcp(
        server, "{not json", {"id": 1, "method": "ping"}, [rpc(1, "ping")], rpc(2, "resources/list"),
        rpc(3, "tools/call", {"name": "delete_everything"}), rpc(4, "tools/call", {"arguments": {}}),
        rpc(5, "tools/call", {"name": "my_pending_decisions", "arguments": {"period": "2026-10", "actor": "sam@example.test"}}))
    assert parse["error"]["code"] == -32700
    assert invalid["error"]["code"] == -32600
    assert batch["error"]["code"] == -32600
    assert unknown_method["error"]["code"] == -32601
    assert unknown_tool["error"]["code"] == -32602
    assert bad_params["error"]["code"] == -32602
    assert bad_args["result"]["isError"] is True and "unknown argument" in bad_args["result"]["content"][0]["text"]


def test_mcp_refuses_a_service_with_a_write_operation():
    class WriteService(StubService):
        operations = {"approve": Operation("approve", "x", "x", "whoami", {"type": "object", "additionalProperties": False},
                                           lambda c, w, a: {}, read_only=False)}
    with pytest.raises(ValueError, match="not read-only"):
        McpServer(WriteService(), lambda: "a.b.c")


# --- configuration fails closed ---

def test_config_refuses_to_start_without_its_settings_and_never_prints_values():
    with pytest.raises(config.ConfigError) as raised:
        config.ServerConfig.from_env({config.ISSUER: "https://login.example.test/v2.0", config.GATEWAY_URL: "postgresql://u:hunter2@h/db"})
    assert config.AUDIENCE in str(raised.value) and config.JWKS_URL in str(raised.value)
    assert "hunter2" not in str(raised.value)
    env = {config.ISSUER: "http://insecure.example.test/", config.AUDIENCE: "api://pc", config.JWKS_URL: "https://x/keys",
           config.GATEWAY_URL: "postgresql://h/db"}
    with pytest.raises(config.ConfigError):
        config.ServerConfig.from_env(env).verifier()  # http issuer
    env[config.ISSUER], env[config.JWKS_URL] = "https://login.example.test/v2.0", "http://x/keys"
    with pytest.raises(config.ConfigError):
        config.ServerConfig.from_env(env).verifier()  # http JWKS


def test_mcp_token_source_prefers_a_refreshable_file(tmp_path):
    token_file = tmp_path / "token"
    token_file.write_text("from.the.file\n", encoding="utf-8")
    source = config.mcp_token_source({config.MCP_TOKEN_FILE: str(token_file), config.MCP_TOKEN: "from.the.env"})
    assert source() == "from.the.file"
    token_file.write_text("refreshed.token.x", encoding="utf-8")
    assert source() == "refreshed.token.x"
    assert config.mcp_token_source({config.MCP_TOKEN: " env.token.x "})() == "env.token.x"
    assert config.mcp_token_source({})() is None
    assert config.mcp_token_source({config.MCP_TOKEN_FILE: str(tmp_path / "missing")})() is None
