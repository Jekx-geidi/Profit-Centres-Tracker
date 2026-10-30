"""Central authorization for the API and the MCP server (docs/AUTH.md §5).

One table of capabilities, used by both. Default deny: an unknown capability, an unknown
role or a caller with no matching role is refused. This is the first gate; row-level
security in the database (0007, 0010) is the second, and decides which rows a permitted
caller sees.

PROPOSED, like the database role model: Finance has not confirmed these boundaries.
"""

from __future__ import annotations

from profit_centres.auth.principal import Caller

# The application roles that may use the API or MCP. `pipeline` is a machine role for the
# loader's own login; it is never an interactive caller, so it has no capability here.
INTERACTIVE_ROLES = frozenset({"reviewer", "cost_owner", "finance", "payment_approver", "admin"})
ANY_SIGNED_IN = "*"  # any caller whose identity is linked, even with no role yet

CAPABILITIES: dict[str, frozenset[str]] = {
    "whoami": frozenset({ANY_SIGNED_IN}),
    # expense_lines and financial_exceptions are readable by every role (0007)
    "read_expense_summary": INTERACTIVE_ROLES,
    "read_open_exceptions": INTERACTIVE_ROLES,
    # a cost owner's own lines awaiting their decision
    "read_own_pending_decisions": frozenset({"cost_owner"}),
}


class AccessDenied(Exception):
    """The caller may not do this. str() is safe to show."""

    def __init__(self, capability: str):
        super().__init__("forbidden")
        self.capability = capability


def allowed(caller: Caller, capability: str) -> bool:
    permitted = CAPABILITIES.get(capability)
    if permitted is None:
        return False
    if ANY_SIGNED_IN in permitted:
        return True
    return bool(permitted & caller.roles & INTERACTIVE_ROLES)


def require(caller: Caller, capability: str) -> None:
    if not allowed(caller, capability):
        raise AccessDenied(capability)
