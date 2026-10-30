"""Read-only MCP over the prototype website's synthetic dataset (prototype/data/synthetic.json).

The same data the Profit Centres prototype shows, for an AI agent to read: expense lines,
cost decisions, exceptions, card and bank activity, rules, mappings and runs. No database, no
sign-in: the file is public synthetic data, and the server refuses any file that is not marked
synthetic or names anyone outside example.test. Real data goes through the authenticated
server (`python -m profit_centres mcp`, docs/AUTH.md), never this one.

The file is re-read on every call, so a rebuilt dataset (prototype/tools/build_data.py) shows
up without a restart.
"""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from profit_centres.server.mcp_stdio import McpServer, _error, _result, _tool_error
from profit_centres.server.service import PERIOD_ARG, BadRequest, Operation, validate

log = logging.getLogger("profit_centres.server.demo")

DEFAULT_DATA = Path(__file__).resolve().parents[3] / "prototype" / "data" / "synthetic.json"
DEMO_DOMAIN = "@example.test"


class NotSynthetic(Exception):
    """The dataset is missing, unreadable, or not clearly synthetic: nothing is served."""


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise NotSynthetic(f"cannot read {path.name}: {error}") from None
    if not isinstance(data, dict) or data.get("meta", {}).get("synthetic") is not True:
        raise NotSynthetic(f"{path.name} is not marked synthetic (meta.synthetic)")
    outsiders = [p for p in data.get("people", {}) if not p.endswith(DEMO_DOMAIN)]
    if outsiders:
        raise NotSynthetic(f"{path.name} names {len(outsiders)} people outside {DEMO_DOMAIN}")
    return data


# --- arguments ---

OWNER_ARG = {"type": "string", "pattern": r"^[^@\s]{1,64}@[^@\s]{1,128}$", "description": "an owner's email"}
CENTRE_ARG = {"type": "string", "pattern": r"^[A-Za-z0-9_.-]{1,64}$", "description": "a cost centre code, e.g. CC-DEMO-IT"}
ENTITY_ARG = {"type": "string", "pattern": r"^[^\x00-\x1f]{1,128}$", "description": "a legal entity name"}
CATEGORY_ARG = {"type": "string", "pattern": r"^[a-z_]{1,64}$", "description": "an exception category, e.g. ownership"}
LINE_ARG = {"type": "string", "pattern": r"^el_[0-9a-f]{16}$", "description": "an expense line id (el_ + 16 hex)"}
LIMIT_ARG = {"type": "integer", "minimum": 1, "maximum": 200, "default": 50}
REFERENCE = ("people", "rules", "mappings", "runs", "duplicates", "fiscus_business_units")
SECTION_ARG = {"type": "string", "pattern": f"^({'|'.join(REFERENCE)})$", "description": f"one of {', '.join(REFERENCE)}"}


def _schema(properties: dict, required: tuple = ()) -> dict:
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


def _match(row: dict, args: dict, *fields: str) -> bool:
    return all(args.get(f) is None or row.get(f) == args[f] for f in fields)


def _decisions_by_line(data: dict) -> dict:
    return {d["line_id"]: d for d in data["decisions"]}


def _with_status(line: dict, decisions: dict) -> dict:
    decision = decisions.get(line["line_id"])
    status = decision["decision"] if decision else ("pending" if line.get("owner") else "no owner")
    return {**line, "decision_status": status}


# --- tools ---

def _overview(data, _, args):
    meta = data["meta"]
    return {"synthetic": True, "entities": meta["entities"], "periods": meta["periods"],
            "currencies_note": meta["currencies_note"], "people": data["people"],
            "counts": {k: len(v) for k, v in data.items() if isinstance(v, list)}}


def _expense_summary(data, _, args):
    lines = [l for l in data["lines"] if _match(l, args, "period")]
    decisions = _decisions_by_line(data)
    totals, centres = defaultdict(lambda: [Decimal(0), 0]), defaultdict(lambda: [Decimal(0), 0])
    status = defaultdict(int)
    for line in lines:
        amount = Decimal(line["amount"])
        for bucket in (totals[line["currency"]], centres[(line["centre"] or "unassigned", line["currency"])]):
            bucket[0] += amount
            bucket[1] += 1
        status[_with_status(line, decisions)["decision_status"]] += 1
    return {"period": args.get("period") or "all",
            "totals": [{"currency": c, "amount": f"{a:.2f}", "lines": n} for c, (a, n) in sorted(totals.items())],
            "by_centre": [{"centre": k, "currency": c, "amount": f"{a:.2f}", "lines": n}
                          for (k, c), (a, n) in sorted(centres.items())],
            "decision_status": dict(sorted(status.items())),
            "note": data["meta"]["currencies_note"] + " Card and bank activity are evidence, not expense."}


def _expense_lines(data, _, args):
    decisions = _decisions_by_line(data)
    rows = [_with_status(l, decisions) for l in data["lines"] if _match(l, args, "period", "owner", "centre", "entity")]
    return {"count": len(rows), "lines": rows[:args["limit"]]}


def _expense_line(data, _, args):
    line = next((l for l in data["lines"] if l["line_id"] == args["line_id"]), None)
    if line is None:
        raise BadRequest(f"no expense line {args['line_id']}")
    rule = next((r for r in data["rules"] if r["id"] == line.get("rule")), None)
    runs = [r["id"] for r in data["runs"] if line["line_id"] in r.get("line_ids", [])]
    return {"line": _with_status(line, _decisions_by_line(data)), "decision": _decisions_by_line(data).get(line["line_id"]),
            "rule": rule, "runs": runs,
            "bank_matches": [b["key"] for b in data["bank"] if line["line_id"] in b.get("ledger_line_ids", [])]}


def _exceptions(data, _, args):
    rows = [e for e in data["exceptions"] if _match(e, args, "category", "owner")]
    return {"count": len(rows), "exceptions": rows[:args["limit"]]}


def _decisions(data, _, args):
    rows = [d for d in data["decisions"] if _match(d, args, "period", "owner")]
    return {"count": len(rows), "decisions": rows[:args["limit"]]}


def _card(data, _, args):
    rows = [c for c in data["card"] if _match(c, args, "period", "centre")]
    return {"count": len(rows), "card_activity": rows[:args["limit"]],
            "note": "Card activity from Fiscus is evidence, never expense: the accounting line is the expense."}


def _bank(data, _, args):
    rows = [b for b in data["bank"] if _match(b, args, "period")]
    return {"count": len(rows), "bank_activity": rows[:args["limit"]],
            "note": "A suggested match is not counted until the reconciliation source confirms it."}


def _reference(data, _, args):
    return {"section": args["section"], "items": data[args["section"]]}


OPERATIONS = {op.name: op for op in (
    Operation("dataset_overview", "Dataset overview", "Entities, periods, people and record counts in the Profit Centres "
              "prototype dataset. Start here.", "demo", _schema({}), _overview),
    Operation("expense_summary", "Expense summary", "Expense totals per currency and per cost centre, with how many "
              "lines are approved, pending or have no owner. Never adds currencies together.", "demo",
              _schema({"period": PERIOD_ARG}), _expense_summary),
    Operation("list_expense_lines", "Expense lines", "Accounting expense lines with their owner, centre and decision "
              "status, filtered by period, owner, centre or entity.", "demo",
              _schema({"period": PERIOD_ARG, "owner": OWNER_ARG, "centre": CENTRE_ARG, "entity": ENTITY_ARG,
                       "limit": LIMIT_ARG}), _expense_lines),
    Operation("get_expense_line", "Expense line detail", "One expense line with its cost decision, ownership rule, "
              "import runs and bank matches.", "demo", _schema({"line_id": LINE_ARG}, ("line_id",)), _expense_line),
    Operation("list_exceptions", "Exceptions", "Open financial exceptions: what is wrong and what information is "
              "needed, filtered by category or owner.", "demo",
              _schema({"category": CATEGORY_ARG, "owner": OWNER_ARG, "limit": LIMIT_ARG}), _exceptions),
    Operation("list_cost_decisions", "Cost decisions", "Cost owners' recorded decisions on expense lines.", "demo",
              _schema({"period": PERIOD_ARG, "owner": OWNER_ARG, "limit": LIMIT_ARG}), _decisions),
    Operation("list_card_activity", "Card activity", "Fiscus card transactions: evidence for expenses, not expenses.",
              "demo", _schema({"period": PERIOD_ARG, "centre": CENTRE_ARG, "limit": LIMIT_ARG}), _card),
    Operation("list_bank_activity", "Bank activity", "Bank transactions and their reconciliation state.", "demo",
              _schema({"period": PERIOD_ARG, "limit": LIMIT_ARG}), _bank),
    Operation("get_reference_data", "Reference data", "People, ownership rules, business-unit mappings, import runs, "
              "duplicates found, or Fiscus business units.", "demo", _schema({"section": SECTION_ARG}, ("section",)),
              _reference),
)}


class DemoService:
    """Same shape as ReadService (operations + read-only), but over the synthetic file."""

    def __init__(self, path: Path = DEFAULT_DATA):
        self.path = path
        self.operations = OPERATIONS

    def call(self, name: str, arguments: dict | None = None) -> dict:
        operation = self.operations[name]
        args = validate(operation, arguments)
        return operation.handler(load(self.path), None, args)


class DemoMcpServer(McpServer):
    server_info = {"name": "profit-centres-demo", "title": "Geidi Profit Centres prototype data (synthetic, read-only)",
                   "version": "0.1.0"}
    instructions = ("Synthetic demonstration data from the Profit Centres prototype website: no real people, "
                    "suppliers or amounts. Read-only. Amounts are strings in their own currency; never add "
                    "currencies together. Card and bank activity are evidence, never expense. "
                    "Call dataset_overview first.")

    def __init__(self, service: DemoService):
        super().__init__(service, token_source=lambda: None)  # no sign-in: the data is public and synthetic

    def _call(self, msg_id, name: str, arguments) -> dict:
        if name not in self.service.operations:
            return _error(msg_id, -32602, f"Unknown tool: {name}")
        try:
            result = self.service.call(name, arguments)
        except BadRequest as error:
            return _tool_error(msg_id, f"Invalid arguments: {error}")
        except NotSynthetic as error:
            log.error("refused to serve: %s", error)
            return _tool_error(msg_id, "The prototype dataset is unavailable or not synthetic; nothing was served.")
        except Exception:
            log.exception("unexpected error in %s", name)
            return _tool_error(msg_id, "Internal error.")
        return _result(msg_id, {"content": [{"type": "text", "text": json.dumps(result)}],
                                "structuredContent": result, "isError": False})
