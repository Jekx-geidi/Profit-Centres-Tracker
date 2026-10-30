"""Read operations shared by the HTTP API and the MCP server (docs/AUTH.md §5, §7).

Every request goes through ReadService.call(token, operation, arguments):

  verify the token → validate the arguments → resolve the caller in the database → check the capability → run the
  operation inside the caller's read-only, row-level-secured session.

The token is verified on every call, so an expired or revoked identity stops working at once.
Operations are read-only by construction: registering one that is not raises. Arguments are
validated strictly; unknown names are refused, so nobody can pass an actor or a role.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Callable

from profit_centres.auth.authz import AccessDenied, require
from profit_centres.auth.principal import Caller
from profit_centres.auth.session import SessionRefused, caller_session

log = logging.getLogger("profit_centres.server")

PERIOD = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class BadRequest(Exception):
    """The arguments are wrong. str() is safe to show."""


class UnknownOperation(BadRequest):
    pass


@dataclass(frozen=True)
class Operation:
    name: str
    title: str
    description: str
    capability: str
    parameters: dict  # JSON Schema (object) for the arguments
    handler: Callable[[object, Caller, dict], dict]
    read_only: bool = True


OPERATIONS: dict[str, Operation] = {}


def register(operation: Operation) -> Operation:
    if not operation.read_only:
        raise ValueError(f"{operation.name}: write operations need approval (docs/AUTH.md §7) and are not supported")
    if operation.name in OPERATIONS:
        raise ValueError(f"{operation.name} is already registered")
    if operation.parameters.get("additionalProperties") is not False:
        raise ValueError(f"{operation.name}: parameters must refuse unknown arguments")
    OPERATIONS[operation.name] = operation
    return operation


def validate(operation: Operation, arguments: dict | None) -> dict:
    """A small, strict subset of JSON Schema: object, known properties, string pattern, integer range."""
    arguments = {} if arguments is None else arguments
    if not isinstance(arguments, dict):
        raise BadRequest("arguments must be an object")
    schema = operation.parameters
    unknown = set(arguments) - set(schema.get("properties", {}))
    if unknown:
        raise BadRequest(f"unknown argument(s): {', '.join(sorted(unknown))}")
    for name in schema.get("required", []):
        if name not in arguments:
            raise BadRequest(f"missing argument: {name}")
    clean = {}
    for name, spec in schema.get("properties", {}).items():
        if name not in arguments:
            if "default" in spec:
                clean[name] = spec["default"]
            continue
        value = arguments[name]
        if spec["type"] == "string":
            if not isinstance(value, str) or ("pattern" in spec and not re.fullmatch(spec["pattern"], value)):
                raise BadRequest(f"{name} must be {spec.get('description', 'a valid string')}")
        elif spec["type"] == "integer":
            if isinstance(value, bool) or not isinstance(value, int) or not spec["minimum"] <= value <= spec["maximum"]:
                raise BadRequest(f"{name} must be a whole number from {spec['minimum']} to {spec['maximum']}")
        clean[name] = value
    return clean


def _money(value) -> str:
    return format(Decimal(value).quantize(Decimal("0.01")), "f")


# --- operations ---

PERIOD_ARG = {"type": "string", "pattern": PERIOD.pattern, "description": "a month as YYYY-MM"}


def _whoami(conn, caller: Caller, args: dict) -> dict:
    return {"actor": caller.actor, "roles": sorted(caller.roles), "issuer": caller.principal.issuer,
            "token_expires_at": caller.principal.expires_at}


def _expense_summary(conn, caller: Caller, args: dict) -> dict:
    rows = conn.execute("select currency, sum(amount), count(*) from profit_centres.expense_lines "
                        "where period = %s group by currency order by currency", (args["period"],)).fetchall()
    return {"period": args["period"],
            "totals": [{"currency": c, "amount": _money(a), "lines": n} for c, a, n in rows],
            "note": "Accounting expense lines only, each currency separately: no conversion, card activity excluded."}


def _open_exceptions(conn, caller: Caller, args: dict) -> dict:
    rows = conn.execute("select id, category, subject, reason, information_needed, period, raised_at "
                        "from profit_centres.financial_exceptions where status = 'open' "
                        "and (%s::text is null or period = %s) order by raised_at desc, id limit %s",
                        (args.get("period"), args.get("period"), args["limit"])).fetchall()
    return {"exceptions": [{"id": str(i), "category": c, "subject": s, "reason": r, "information_needed": n,
                            "period": p, "raised_at": t.isoformat()} for i, c, s, r, n, p, t in rows]}


def _my_pending_decisions(conn, caller: Caller, args: dict) -> dict:
    # The owner is the database's current_actor(), never an argument.
    rows = conn.execute("""
        select l.line_id, l.supplier, l.amount, l.currency, l.line_date
        from profit_centres.expense_lines l
        where l.period = %s
          and profit_centres.accountable_owner(l.id) = profit_centres.current_actor()
          and not exists (select 1 from profit_centres.effective_cost_decisions d where d.expense_line_id = l.id)
        order by l.line_date, l.line_id""", (args["period"],)).fetchall()
    return {"period": args["period"], "owner": caller.actor,
            "lines": [{"line_id": i, "supplier": s, "amount": _money(a), "currency": c, "date": d.isoformat()}
                      for i, s, a, c, d in rows]}


register(Operation("whoami", "Who am I", "The signed-in actor and the roles the database holds for them now.",
                   "whoami", {"type": "object", "properties": {}, "additionalProperties": False}, _whoami))
register(Operation("expense_summary", "Expense summary", "Accounting expense totals for a month, per currency.",
                   "read_expense_summary",
                   {"type": "object", "properties": {"period": PERIOD_ARG}, "required": ["period"],
                    "additionalProperties": False}, _expense_summary))
register(Operation("open_exceptions", "Open exceptions", "Open financial exceptions, newest first.",
                   "read_open_exceptions",
                   {"type": "object", "properties": {
                       "period": PERIOD_ARG,
                       "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50}},
                    "additionalProperties": False}, _open_exceptions))
register(Operation("my_pending_decisions", "My pending decisions",
                   "The caller's own expense lines in a month that still need their cost decision.",
                   "read_own_pending_decisions",
                   {"type": "object", "properties": {"period": PERIOD_ARG}, "required": ["period"],
                    "additionalProperties": False}, _my_pending_decisions))


@dataclass
class ReadService:
    """`verifier` has verify(token) -> VerifiedPrincipal; `connect` opens a gateway connection."""
    verifier: object
    connect: Callable[[], object]
    operations: dict[str, Operation] = field(default_factory=lambda: OPERATIONS)

    def call(self, token: str, name: str, arguments: dict | None = None) -> dict:
        principal = self.verifier.verify(token)  # first: an unauthenticated caller learns nothing else (401)
        operation = self.operations.get(name)
        if operation is None:
            raise UnknownOperation(f"unknown operation: {name}")
        args = validate(operation, arguments)
        with caller_session(self.connect, principal) as (conn, caller):
            try:
                require(caller, operation.capability)
            except AccessDenied:
                log.info("denied %s to %s (roles %s)", name, caller.actor, sorted(caller.roles))
                raise
            return operation.handler(conn, caller, args)


__all__ = ["AccessDenied", "BadRequest", "OPERATIONS", "Operation", "ReadService", "SessionRefused",
           "UnknownOperation", "register", "validate"]
