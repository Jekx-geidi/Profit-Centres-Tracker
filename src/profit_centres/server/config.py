"""Server settings from the environment (docs/AUTH.md §6). Fail closed: anything required and
missing stops the server before it listens. Error messages name variables, never their values."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ISSUER = "PROFIT_CENTRES_AUTH_ISSUER"
AUDIENCE = "PROFIT_CENTRES_AUTH_AUDIENCE"
JWKS_URL = "PROFIT_CENTRES_AUTH_JWKS_URL"
ALGORITHMS = "PROFIT_CENTRES_AUTH_ALGORITHMS"
TENANT_ID = "PROFIT_CENTRES_AUTH_TENANT_ID"
MAX_LIFETIME = "PROFIT_CENTRES_AUTH_MAX_LIFETIME_SECONDS"
GATEWAY_URL = "PROFIT_CENTRES_GATEWAY_DATABASE_URL"
MCP_TOKEN = "PROFIT_CENTRES_MCP_ACCESS_TOKEN"
MCP_TOKEN_FILE = "PROFIT_CENTRES_MCP_TOKEN_FILE"


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class ServerConfig:
    issuer: str
    audience: str
    jwks_url: str
    algorithms: frozenset[str]
    tenant_id: str | None
    max_lifetime_seconds: int
    gateway_url: str

    @classmethod
    def from_env(cls, env=os.environ) -> "ServerConfig":
        missing = [name for name in (ISSUER, AUDIENCE, JWKS_URL, GATEWAY_URL) if not env.get(name)]
        if missing:
            raise ConfigError(f"not set: {', '.join(missing)} (docs/AUTH.md section 6). Nothing was started.")
        try:
            lifetime = int(env.get(MAX_LIFETIME, "86400"))
        except ValueError:
            raise ConfigError(f"{MAX_LIFETIME} must be a whole number of seconds") from None
        algorithms = frozenset(a.strip() for a in env.get(ALGORITHMS, "RS256").split(",") if a.strip())
        return cls(issuer=env[ISSUER], audience=env[AUDIENCE], jwks_url=env[JWKS_URL], algorithms=algorithms,
                   tenant_id=env.get(TENANT_ID) or None, max_lifetime_seconds=lifetime, gateway_url=env[GATEWAY_URL])

    def verifier(self):
        from profit_centres.auth.tokens import JwksUrlKeySet, TokenPolicy, TokenVerifier
        try:
            policy = TokenPolicy(issuer=self.issuer, audience=self.audience, algorithms=self.algorithms,
                                 tenant_id=self.tenant_id, max_lifetime_seconds=self.max_lifetime_seconds)
            return TokenVerifier(policy, JwksUrlKeySet(self.jwks_url))
        except ValueError as error:
            raise ConfigError(str(error)) from None

    def connect(self):
        """A connection factory for the gateway login."""
        import psycopg
        url = self.gateway_url
        return lambda: psycopg.connect(url, application_name="profit-centres-api", connect_timeout=10)


def mcp_token_source(env=os.environ):
    """Read the token on every call: from the file if one is named (refreshable), else the variable."""
    def source() -> str | None:
        path = env.get(MCP_TOKEN_FILE)
        if path:
            try:
                return Path(path).read_text(encoding="utf-8").strip() or None
            except OSError:
                return None
        return (env.get(MCP_TOKEN) or "").strip() or None
    return source
