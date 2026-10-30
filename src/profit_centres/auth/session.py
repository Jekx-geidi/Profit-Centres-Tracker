"""The database session one API or MCP request runs in (docs/AUTH.md §4, §6).

The backend connects with its own login (the gateway): NOINHERIT, a member of
profit_centres_gateway and profit_centres_reader, and listed in trusted_claim_logins by the
owner. For each request, in one read-only transaction:

  1. refuse a privileged connection (superuser, BYPASSRLS, the schema owner, a member of the
     write role, or a login that holds any table privilege before a role is set);
  2. SET LOCAL ROLE profit_centres_gateway; resolve (issuer, subject) through
     resolve_identity(). No active link: refused;
  3. SET LOCAL ROLE profit_centres_reader: from here nothing can be written;
  4. set request.jwt.claims for this transaction only, to the resolved actor;
  5. require current_actor() to equal that actor. If the login is not trusted (0010), the
     database would see the login's own name: refused, never continued as someone else;
  6. read the actor's active roles from user_roles, as the database holds them now.

The actor and roles never come from the client or from a token claim. Everything is LOCAL to
the transaction, so nothing survives on the connection afterwards.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Callable, Iterator

from profit_centres.auth.principal import Caller, VerifiedPrincipal

STATEMENT_TIMEOUT_MS = 15000  # one slow query cannot hold a connection open indefinitely


class SessionRefused(Exception):
    """The request cannot run. str() is safe to show; `reason` is for logs only."""

    def __init__(self, reason: str, public: str = "service unavailable"):
        super().__init__(public)
        self.reason = reason


class UnknownIdentity(SessionRefused):
    def __init__(self):
        super().__init__("no active identity link for this issuer and subject", public="forbidden")


@contextmanager
def caller_session(connect: Callable[[], object], principal: VerifiedPrincipal) -> Iterator[tuple[object, Caller]]:
    """Yield (connection, caller) inside a read-only transaction. `connect` returns a new psycopg
    connection for the gateway login; it is closed afterwards."""
    conn = connect()
    try:
        conn.autocommit = True  # the transaction below is explicit
        with conn.transaction():
            conn.execute("set transaction isolation level repeatable read, read only")
            conn.execute(f"set local statement_timeout = {STATEMENT_TIMEOUT_MS}")
            _refuse_privileged(conn)
            conn.execute("set local role profit_centres_gateway")
            actor = conn.execute("select profit_centres.resolve_identity(%s, %s)",
                                 (principal.issuer, principal.subject)).fetchone()[0]
            if actor is None:
                raise UnknownIdentity()
            conn.execute("set local role profit_centres_reader")
            conn.execute("select set_config('request.jwt.claims', %s, true)", (json.dumps({"email": actor}),))
            seen = conn.execute("select profit_centres.current_actor()").fetchone()[0]
            if seen != actor:
                raise SessionRefused("the gateway login is not trusted to assert an identity (trusted_claim_logins)")
            _refuse_writable(conn)
            roles = frozenset(r[0] for r in conn.execute(
                "select role from profit_centres.user_roles where actor = profit_centres.current_actor() "
                "and revoked_at is null"))
            yield conn, Caller(principal=principal, actor=actor, roles=roles)
    finally:
        conn.close()


def _refuse_privileged(conn) -> None:
    # has_table_privilege(session_user, …) counts inherited grants, so it also catches a PostgreSQL 16+
    # grant made WITH INHERIT TRUE to an otherwise NOINHERIT login.
    row = conn.execute("select r.rolsuper, r.rolbypassrls, r.rolinherit, "
                       "pg_get_userbyid(n.nspowner) = session_user, "
                       "pg_has_role(session_user, 'profit_centres_app', 'MEMBER'), "
                       "exists (select 1 from pg_class c where c.relnamespace = n.oid "
                       "        and c.relkind in ('r', 'v', 'm', 'p') "
                       "        and has_table_privilege(session_user, c.oid, 'SELECT, INSERT, UPDATE, DELETE, TRUNCATE')) "
                       "from pg_roles r, pg_namespace n "
                       "where r.rolname = session_user and n.nspname = 'profit_centres'").fetchone()
    if row is None:
        raise SessionRefused("schema profit_centres or the login was not found")
    superuser, bypass, inherit, owner, writer, holds = row
    if superuser or bypass or owner:
        raise SessionRefused("the gateway login must not be a superuser, bypass RLS or own the schema")
    if writer:
        raise SessionRefused("the gateway login must not be a member of profit_centres_app (the write role)")
    if inherit or holds:
        raise SessionRefused("the gateway login must be NOINHERIT, so it holds no privilege until a request sets a role")


def _refuse_writable(conn) -> None:
    writable = conn.execute(
        "select exists (select 1 from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = 'profit_centres' and c.relkind in ('r', 'v', 'm', 'p') "
        "and has_table_privilege(current_user, c.oid, 'INSERT, UPDATE, DELETE, TRUNCATE'))").fetchone()[0]
    if writable:
        raise SessionRefused("the request role can write; the API and MCP are read-only")
