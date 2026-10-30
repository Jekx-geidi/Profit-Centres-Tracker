"""Who is calling, after verification (docs/AUTH.md §3–4). Immutable by construction."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class VerifiedPrincipal:
    """A token that passed every check. (issuer, subject) is the identity; the email is display
    only and is never used to decide who someone is or what they may do."""
    issuer: str
    subject: str
    audience: str
    expires_at: int
    issued_at: int
    display_email: str | None = None


@dataclass(frozen=True)
class Caller:
    """A verified principal resolved to an actor through identity_links, with the roles the
    database holds for that actor right now. Built by the server for each request; the client
    cannot supply any of it."""
    principal: VerifiedPrincipal
    actor: str
    roles: frozenset[str]
