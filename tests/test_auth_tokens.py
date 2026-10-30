"""Bearer token verification (docs/AUTH.md §3). Offline: throwaway keys, synthetic claims."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

import pytest

pytest.importorskip("jwt")

from cryptography.hazmat.primitives import serialization  # noqa: E402

import auth_tokens_helper as t  # noqa: E402
from jwt import PyJWK  # noqa: E402
from profit_centres.auth.tokens import JwksUrlKeySet, StaticKeySet, TokenError, TokenPolicy, TokenVerifier  # noqa: E402

NOW = 1_800_000_000.0


def fixed(now=NOW):
    return lambda: now


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unsigned(header: dict, body: dict, signature: bytes = b"") -> str:
    head, payload = b64(json.dumps(header).encode()), b64(json.dumps(body).encode())
    return f"{head}.{payload}.{b64(signature)}"


def claims(**overrides) -> dict:
    body = {"iss": t.ISSUER, "aud": t.AUDIENCE, "sub": "sub-alex", "tid": t.TENANT, "iat": int(NOW), "exp": int(NOW) + 600}
    body.update(overrides)
    return body


def test_a_valid_token_gives_an_immutable_principal_keyed_by_issuer_and_subject():
    principal = t.verifier(clock=fixed()).verify(t.mint(now=NOW))
    assert (principal.issuer, principal.subject, principal.audience) == (t.ISSUER, "sub-alex", t.AUDIENCE)
    assert principal.expires_at == int(NOW) + 3600
    with pytest.raises(AttributeError):
        principal.subject = "sub-sam"  # frozen


def test_rsa_and_ec_keys_both_verify():
    v = t.verifier(clock=fixed())
    assert v.verify(t.mint(now=NOW)).subject == "sub-alex"
    assert v.verify(t.mint(now=NOW, key=t.EC_KEY, alg="ES256", kid="ec-1")).subject == "sub-alex"


@pytest.mark.parametrize("case, token", [
    ("wrong issuer", lambda: t.mint(now=NOW, iss="https://evil.example.test/v2.0")),
    ("wrong audience", lambda: t.mint(now=NOW, aud="api://someone-else")),
    ("wrong tenant", lambda: t.mint(now=NOW, tid="11111111-1111-4111-8111-111111111111")),
    ("expired", lambda: t.mint(now=NOW - 7200, lifetime=600)),
    ("not yet valid", lambda: t.mint(now=NOW, nbf=int(NOW) + 3600)),
    ("issued in the future", lambda: t.mint(now=NOW + 3600)),
    ("lifetime too long", lambda: t.mint(now=NOW, lifetime=3 * 24 * 3600)),
    ("no exp", lambda: t.mint(now=NOW, drop=("exp",))),
    ("no iat", lambda: t.mint(now=NOW, drop=("iat",))),
    ("no sub", lambda: t.mint(now=NOW, drop=("sub",))),
    ("no aud", lambda: t.mint(now=NOW, drop=("aud",))),
    ("boolean exp", lambda: t.mint(now=NOW, exp=True)),
    ("empty subject", lambda: t.mint("", now=NOW)),
    ("signed by an unknown key", lambda: t.mint(now=NOW, key=t.OTHER_RSA_KEY)),
    ("unknown kid", lambda: t.mint(now=NOW, kid="rsa-9")),
    ("no kid", lambda: t.mint(now=NOW, kid="")),
    ("RSA key used with the EC kid", lambda: t.mint(now=NOW, kid="ec-1")),
    ("alg not in the policy", lambda: t.mint(now=NOW, alg="RS512")),
])
def test_every_failed_check_is_refused(case, token):
    with pytest.raises(TokenError) as raised:
        t.verifier(clock=fixed()).verify(token())
    assert str(raised.value) == "invalid token"  # the reason never reaches the client


def test_a_tampered_payload_is_refused():
    head, _, signature = t.mint(now=NOW).split(".")
    forged = b64(json.dumps(claims(sub="sub-finance")).encode())
    with pytest.raises(TokenError):
        t.verifier(clock=fixed()).verify(f"{head}.{forged}.{signature}")


def test_alg_none_is_refused():
    with pytest.raises(TokenError):
        t.verifier(clock=fixed()).verify(unsigned({"alg": "none", "kid": "rsa-1", "typ": "JWT"}, claims()))


def test_hmac_signed_with_the_public_key_is_refused():
    """Algorithm confusion: HS256 'signed' with the RSA public key as the shared secret."""
    public_pem = t.RSA_KEY.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    header = {"alg": "HS256", "kid": "rsa-1", "typ": "JWT"}
    signing_input = f"{b64(json.dumps(header).encode())}.{b64(json.dumps(claims()).encode())}"
    signature = hmac.new(public_pem, signing_input.encode(), hashlib.sha256).digest()
    for algorithms in (frozenset({"RS256"}), frozenset({"RS256", "ES256"})):
        with pytest.raises(TokenError):
            t.verifier(clock=fixed(), algorithms=algorithms).verify(f"{signing_input}.{b64(signature)}")


@pytest.mark.parametrize("junk", ["", "abc", "a.b", "a.b.c.d", "Bearer x.y.z", "x" * 20000, None, 42])
def test_garbage_is_refused(junk):
    with pytest.raises(TokenError):
        t.verifier(clock=fixed()).verify(junk)


def test_clock_skew_is_tolerated_only_within_the_leeway():
    v = t.verifier(clock=fixed())
    assert v.verify(t.mint(now=NOW - 3600 + 30, lifetime=3600)).subject  # expired 30 s ago, leeway 60 s
    with pytest.raises(TokenError):
        v.verify(t.mint(now=NOW - 3600 - 120, lifetime=3600))  # expired 120 s ago


def test_the_policy_refuses_unsafe_settings():
    for bad in (dict(issuer="http://login.example.test/"), dict(audience=""), dict(algorithms=frozenset({"HS256"})),
                dict(algorithms=frozenset({"none"})), dict(algorithms=frozenset()),
                dict(leeway_seconds=-1), dict(leeway_seconds=301),
                dict(max_lifetime_seconds=0), dict(max_lifetime_seconds=24 * 3600 + 1)):
        with pytest.raises(ValueError):
            t.policy(**bad)


class FakeJwksClient:
    """Stands in for PyJWKClient: counts fetches; `published` is what the issuer serves now."""

    def __init__(self, published):
        self.published, self.cached, self.fetches = published, None, 0

    def get_signing_keys(self, refresh=False):
        if refresh or self.cached is None:
            self.fetches += 1
            self.cached = [PyJWK(k) for k in self.published]
        return self.cached

    @staticmethod
    def match_kid(keys, kid):
        return next((k for k in keys if k.key_id == kid), None)


def test_unknown_kids_cannot_force_a_jwks_fetch_on_every_request():
    clock = [1000.0]
    keys = JwksUrlKeySet("https://login.example.test/keys", min_refresh_seconds=300, clock=lambda: clock[0])
    keys._client = fake = FakeJwksClient(t.JWKS["keys"][:1])
    assert keys.key_for("rsa-1").key_id == "rsa-1" and fake.fetches == 1
    for n in range(50):  # an attacker's random kids: one refetch, then refused from the cache
        with pytest.raises(TokenError):
            keys.key_for(f"random-{n}")
    assert fake.fetches == 2
    fake.published = t.JWKS["keys"]  # the issuer rotates in a new key
    with pytest.raises(TokenError):
        keys.key_for("ec-1")  # still inside the refresh window
    clock[0] += 301
    assert keys.key_for("ec-1").key_id == "ec-1" and fake.fetches == 3


def test_the_jwks_url_must_be_https():
    with pytest.raises(ValueError):
        JwksUrlKeySet("http://login.example.test/keys")


def test_without_a_tenant_setting_any_tenant_from_the_issuer_is_accepted():
    """The issuer pins the tenant for Entra v2 anyway; tenant_id is an extra check, not the only one."""
    v = TokenVerifier(TokenPolicy(issuer=t.ISSUER, audience=t.AUDIENCE), StaticKeySet(t.JWKS), clock=fixed())
    assert v.verify(t.mint(now=NOW, drop=("tid",))).subject == "sub-alex"


def test_the_real_clock_is_used_by_default():
    v = t.verifier()
    assert v.verify(t.mint()).subject == "sub-alex"
    with pytest.raises(TokenError):
        v.verify(t.mint(now=time.time() - 7200, lifetime=600))
