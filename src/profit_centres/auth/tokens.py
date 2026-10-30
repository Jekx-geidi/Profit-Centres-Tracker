"""Bearer token verification (Phase 1.6B, docs/AUTH.md §3).

A token is accepted only if every check passes: an allow-listed asymmetric algorithm, a known
signing key (by kid), a valid signature, the configured issuer and audience, exp and iat present
and in range, nbf respected, a bounded lifetime and, for Entra, the configured tenant.
Anything else raises TokenError with a fixed, generic message: the reason is logged by the
caller, never returned to the client.

Needs the optional `auth` extra (PyJWT with cryptography).
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Protocol

import jwt
from jwt import PyJWK

from profit_centres.auth.principal import VerifiedPrincipal

# Asymmetric only. HS* would let anyone holding the shared secret mint tokens, and accepting it
# beside RS*/ES* opens algorithm confusion. "none" is never accepted.
ALLOWED_ALGORITHMS = frozenset({"RS256", "RS384", "RS512", "PS256", "ES256", "ES384"})


def _is_time(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class TokenError(Exception):
    """The token was not accepted. str() is safe to show; `reason` is for logs only."""

    def __init__(self, reason: str):
        super().__init__("invalid token")
        self.reason = reason


class KeySet(Protocol):
    def key_for(self, kid: str) -> PyJWK:  # raises TokenError if unknown
        ...


@dataclass(frozen=True)
class StaticKeySet:
    """Keys given directly as a JWKS document (tests, or keys pinned in configuration)."""
    jwks: dict

    def key_for(self, kid: str) -> PyJWK:
        for key in self.jwks.get("keys", []):
            if key.get("kid") == kid:
                return PyJWK(key)
        raise TokenError(f"unknown signing key {kid!r}")


class JwksUrlKeySet:
    """Keys fetched from the issuer's JWKS endpoint over HTTPS, cached by PyJWT.

    An unknown kid refetches the JWKS (the issuer may have rotated keys), but at most once per
    `min_refresh_seconds`: otherwise anyone could make the server fetch the JWKS on every request
    by sending random kids, before any signature is checked."""

    def __init__(self, url: str, timeout: float = 5.0, min_refresh_seconds: float = 300.0, clock=time.monotonic):
        if not url.startswith("https://"):
            raise ValueError("the JWKS URL must use https")
        self._client = jwt.PyJWKClient(url, cache_keys=True, lifespan=3600, timeout=timeout)
        self._min_refresh = min_refresh_seconds
        self._clock = clock
        self._last_refresh: float | None = None
        self._lock = threading.Lock()

    def key_for(self, kid: str) -> PyJWK:
        try:
            with self._lock:
                key = self._client.match_kid(self._client.get_signing_keys(), kid)
                now = self._clock()
                if key is None and (self._last_refresh is None or now - self._last_refresh >= self._min_refresh):
                    self._last_refresh = now
                    key = self._client.match_kid(self._client.get_signing_keys(refresh=True), kid)
        except jwt.PyJWKClientError as error:
            raise TokenError(f"signing keys not available: {error}") from None
        if key is None:
            raise TokenError(f"unknown signing key {kid!r}")
        return key


@dataclass(frozen=True)
class TokenPolicy:
    issuer: str
    audience: str
    algorithms: frozenset[str] = frozenset({"RS256"})
    tenant_id: str | None = None          # Entra: require tid to equal this
    leeway_seconds: int = 60              # clock skew allowed on exp, nbf and iat
    max_lifetime_seconds: int = 24 * 3600  # exp - iat may not exceed this

    def __post_init__(self):
        if not self.issuer.startswith("https://"):
            raise ValueError("the issuer must be an https URL")
        if not self.audience:
            raise ValueError("an audience is required")
        if not self.algorithms or not self.algorithms <= ALLOWED_ALGORITHMS:
            raise ValueError(f"algorithms must be a non-empty subset of {sorted(ALLOWED_ALGORITHMS)}")
        if not 0 <= self.leeway_seconds <= 300:
            raise ValueError("leeway_seconds must be from 0 to 300")
        if not 60 <= self.max_lifetime_seconds <= 24 * 3600:
            raise ValueError("max_lifetime_seconds must be from 60 to 86400")


@dataclass
class TokenVerifier:
    policy: TokenPolicy
    keys: KeySet
    clock: object = field(default=time.time)  # injectable for tests

    def verify(self, token: str) -> VerifiedPrincipal:
        if not isinstance(token, str) or token.count(".") != 2 or len(token) > 16384:
            raise TokenError("not a compact JWS")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as error:
            raise TokenError(f"unreadable header: {error}") from None
        alg, kid = header.get("alg"), header.get("kid")
        if alg not in self.policy.algorithms:
            raise TokenError(f"algorithm {alg!r} not allowed")
        if not isinstance(kid, str) or not kid:
            raise TokenError("no kid")
        key = self.keys.key_for(kid)
        if key.algorithm_name and key.algorithm_name != alg:
            raise TokenError("key and token algorithms differ")
        now = float(self.clock())
        try:
            claims = self._decode_at(token, key, alg, now)
        except jwt.PyJWTError as error:
            raise TokenError(f"rejected: {type(error).__name__}: {error}") from None
        return self._principal(claims)

    def _decode_at(self, token, key, alg, now):
        """PyJWT checks signature, issuer, audience and that the claims exist; the time checks are
        done here, against one clock reading, so they are explicit and testable."""
        claims = jwt.decode(
            token, key.key, algorithms=[alg], audience=self.policy.audience, issuer=self.policy.issuer,
            options={"require": ["exp", "iat", "iss", "aud", "sub"], "verify_signature": True,
                     "verify_aud": True, "verify_iss": True,
                     "verify_exp": False, "verify_nbf": False, "verify_iat": False})
        leeway = self.policy.leeway_seconds
        for name in ("exp", "iat", "nbf"):
            if name in claims and not _is_time(claims[name]):
                raise jwt.InvalidTokenError(f"{name} is not a number")
        if claims["exp"] + leeway <= now:
            raise jwt.ExpiredSignatureError("expired")
        if "nbf" in claims and claims["nbf"] - leeway > now:
            raise jwt.ImmatureSignatureError("not yet valid")
        if claims["iat"] - leeway > now:
            raise jwt.ImmatureSignatureError("issued in the future")
        return claims

    def _principal(self, claims: dict) -> VerifiedPrincipal:
        if claims["exp"] - claims["iat"] > self.policy.max_lifetime_seconds:
            raise TokenError("lifetime longer than allowed")
        if self.policy.tenant_id is not None and claims.get("tid") != self.policy.tenant_id:
            raise TokenError("wrong tenant")
        subject = claims["sub"]
        if not isinstance(subject, str) or not subject or len(subject) > 255:
            raise TokenError("bad subject")
        return VerifiedPrincipal(
            issuer=claims["iss"], subject=subject, audience=self.policy.audience,
            expires_at=int(claims["exp"]), issued_at=int(claims["iat"]),
            display_email=claims.get("email") or claims.get("preferred_username"))
