"""The prototype-data MCP (profit_centres.server.demo): read-only, synthetic data only."""

from __future__ import annotations

import io
import json

import pytest

pytest.importorskip("jwt")  # mcp_stdio imports the token module

from profit_centres.__main__ import main  # noqa: E402
from profit_centres.server.demo import DEFAULT_DATA, DemoMcpServer, DemoService, NotSynthetic, load  # noqa: E402


def session(server, *messages):
    out = io.StringIO()
    server.serve(io.StringIO("".join(json.dumps(m) + "\n" for m in messages)), out)
    return {r["id"]: r for r in map(json.loads, out.getvalue().splitlines())}


def call(name, arguments=None, path=DEFAULT_DATA):
    reply = session(DemoMcpServer(DemoService(path)), {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                       "params": {"name": name, "arguments": arguments or {}}})[1]
    return reply.get("result", reply.get("error"))


def test_the_tools_cover_the_website_and_are_all_read_only():
    tools = session(DemoMcpServer(DemoService()), {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})[1]["result"]["tools"]
    assert {t["name"] for t in tools} == {
        "dataset_overview", "expense_summary", "list_expense_lines", "get_expense_line", "list_exceptions",
        "list_cost_decisions", "list_card_activity", "list_bank_activity", "get_reference_data"}
    for tool in tools:
        assert tool["annotations"]["readOnlyHint"] and not tool["annotations"]["destructiveHint"]
        assert tool["inputSchema"]["additionalProperties"] is False


def test_the_summary_matches_the_lines_and_never_adds_currencies():
    data = load(DEFAULT_DATA)
    summary = call("expense_summary", {"period": "2026-10"})["structuredContent"]
    lines = [l for l in data["lines"] if l["period"] == "2026-10"]
    assert [t["currency"] for t in summary["totals"]] == sorted({l["currency"] for l in lines})
    assert sum(t["lines"] for t in summary["totals"]) == len(lines) == sum(summary["decision_status"].values())
    assert "no approved conversion basis" in summary["note"]


def test_filters_details_and_reference_data():
    lines = call("list_expense_lines", {"owner": "sam.chen@example.test", "limit": 200})["structuredContent"]
    assert lines["count"] > 0 and all(l["owner"] == "sam.chen@example.test" for l in lines["lines"])
    detail = call("get_expense_line", {"line_id": lines["lines"][0]["line_id"]})["structuredContent"]
    assert detail["line"]["line_id"] == lines["lines"][0]["line_id"] and "decision_status" in detail["line"]
    assert call("get_reference_data", {"section": "rules"})["structuredContent"]["items"]
    assert "evidence" in call("list_card_activity", {"period": "2026-10"})["structuredContent"]["note"]


@pytest.mark.parametrize("name, arguments", [
    ("list_expense_lines", {"actor": "admin.demo@example.test"}),
    ("list_expense_lines", {"limit": 0}),
    ("expense_summary", {"period": "2026-13"}),
    ("get_expense_line", {}),
    ("get_expense_line", {"line_id": "el_0000000000000000"}),
    ("get_reference_data", {"section": "__class__"}),
])
def test_bad_arguments_are_refused(name, arguments):
    result = call(name, arguments)
    assert result["isError"] is True and result["content"][0]["text"].startswith("Invalid arguments")


def test_unknown_tools_are_a_protocol_error():
    assert call("delete_everything")["code"] == -32602


@pytest.mark.parametrize("change", [
    lambda d: d["meta"].update(synthetic=False),
    lambda d: d["meta"].pop("synthetic"),
    lambda d: d["people"].update({"someone@geidi.com": "A real person"}),
])
def test_only_clearly_synthetic_data_is_served(tmp_path, change):
    data = json.loads(DEFAULT_DATA.read_text(encoding="utf-8"))
    change(data)
    path = tmp_path / "data.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(NotSynthetic):
        load(path)
    result = call("dataset_overview", path=path)
    assert result["isError"] is True and "someone@geidi.com" not in json.dumps(result)
    assert main(["mcp-demo", "--data", str(path)]) == 2  # refuses to start


def test_the_shipped_prototype_dataset_is_synthetic():
    data = load(DEFAULT_DATA)
    assert data["meta"]["synthetic"] is True and data["lines"]
