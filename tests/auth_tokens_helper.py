"""Throwaway signing keys and tokens for the auth tests. Generated per test run; never real."""

from __future__ import annotations

import json
import time

import jwt
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from jwt.algorithms import ECAlgorithm, RSAAlgorithm

from profit_centres.auth.tokens import StaticKeySet, TokenPolicy, TokenVerifier

ISSUER = "https://login.example.test/00000000-0000-4000-8000-000000000000/v2.0"
AUDIENCE = "api://profit-centres-test"
TENANT = "00000000-0000-4000-8000-000000000000"

RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
EC_KEY = ec.generate_private_key(ec.SECP256R1())


def _jwk(public_key, kid: str, algorithm) -> dict:
    jwk = json.loads(algorithm.to_jwk(public_key))
    jwk.update(kid=kid, use="sig")
    return jwk


JWKS = {"keys": [_jwk(RSA_KEY.public_key(), "rsa-1", RSAAlgorithm), _jwk(EC_KEY.public_key(), "ec-1", ECAlgorithm)]}


def policy(**overrides) -> TokenPolicy:
    settings = dict(issuer=ISSUER, audience=AUDIENCE, algorithms=frozenset({"RS256", "ES256"}), tenant_id=TENANT)
    settings.update(overrides)
    return TokenPolicy(**settings)


def verifier(clock=time.time, **overrides) -> TokenVerifier:
    return TokenVerifier(policy(**overrides), StaticKeySet(JWKS), clock=clock)


def mint(subject: str = "sub-alex", *, key=RSA_KEY, alg: str = "RS256", kid: str = "rsa-1", now: float | None = None,
         lifetime: int = 3600, drop: tuple = (), headers: dict | None = None, **claims) -> str:
    now = time.time() if now is None else now
    body = {"iss": ISSUER, "aud": AUDIENCE, "sub": subject, "tid": TENANT, "iat": int(now), "nbf": int(now),
            "exp": int(now) + lifetime, "email": f"{subject}@example.test"}
    body.update(claims)
    for name in drop:
        body.pop(name, None)
    return jwt.encode(body, key, algorithm=alg, headers={"kid": kid, **(headers or {})})
