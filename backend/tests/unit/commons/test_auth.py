"""AuthService verifies RS256 tokens offline and exchanges tokens over mocked HTTP."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs

import httpx
import jwt
import pytest
import respx
from cryptography.hazmat.primitives.asymmetric import rsa

from rag.commons.auth import AuthService, Claims, Entitlements
from rag.commons.errors import AppError, ErrorCode
from rag.commons.settings import Settings

ISSUER = "http://localhost:8080/realms/rag"
TOKEN_URL = "http://localhost:8080/realms/rag/protocol/openid-connect/token"
AUDIENCE = "rag-bff"


@dataclass
class FakeJwksClient:
    key: Any
    calls: int = 0
    requested_tokens: list[str] = field(default_factory=list)

    def get_signing_key_from_jwt(self, token: str) -> SimpleNamespace:
        self.calls += 1
        self.requested_tokens.append(token)
        return SimpleNamespace(key=self.key)


def _private_key() -> Any:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


PRIVATE_KEY = _private_key()
OTHER_PRIVATE_KEY = _private_key()
PUBLIC_KEY = PRIVATE_KEY.public_key()


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "oidc_issuer": ISSUER,
        "oidc_jwks_url": f"{ISSUER}/protocol/openid-connect/certs",
        "oidc_token_url": TOKEN_URL,
        "oidc_audience": AUDIENCE,
        "oidc_azp_allowlist": frozenset({"rag-web"}),
        "oidc_client_id": "rag-file-service",
        "oidc_client_secret": "test-client-secret",
    }
    values.update(overrides)
    return Settings(**values)


def _payload(**overrides: Any) -> dict[str, Any]:
    now = int(time.time())
    payload: dict[str, Any] = {
        "sub": "u-1042",
        "iss": ISSUER,
        "aud": AUDIENCE,
        "exp": now + 300,
        "nbf": now - 5,
        "iat": now - 5,
        "azp": "rag-web",
        "tenant": "acme",
        "roles": ["user"],
        "groups": ["/acme/geneva"],
        "scope": "openid profile",
    }
    payload.update(overrides)
    return payload


def _token(payload: dict[str, Any] | None = None, key: Any = PRIVATE_KEY) -> str:
    return jwt.encode(payload or _payload(), key, algorithm="RS256", headers={"kid": "k1"})


def _service(settings: Settings | None = None, jwks: FakeJwksClient | None = None) -> AuthService:
    return AuthService(
        settings or _settings(),
        jwks_client=jwks or FakeJwksClient(PUBLIC_KEY),
    )


def test_verify_returns_claims_and_entitlements() -> None:
    service = _service()

    claims = service.verify(_token())

    assert isinstance(claims, Claims)
    assert claims.sub == "u-1042"
    assert claims.tenant == "acme"
    assert claims.roles == ("user",)
    assert claims.groups == ("/acme/geneva",)
    assert claims.scopes == frozenset({"openid", "profile"})
    assert claims.entitlements() == Entitlements(
        user_id="u-1042",
        tenant="acme",
        roles=frozenset({"user"}),
        groups=frozenset({"/acme/geneva"}),
    )


def test_verify_accepts_list_audience() -> None:
    claims = _service().verify(_token(_payload(aud=["rag-bff", "other"])))

    assert claims.aud == ("rag-bff", "other")


def test_verify_rejects_wrong_issuer() -> None:
    with pytest.raises(AppError) as caught:
        _service().verify(_token(_payload(iss="https://evil.example/realms/rag")))

    assert caught.value.code == ErrorCode.INVALID_TOKEN
    assert caught.value.is_permanent


def test_verify_rejects_wrong_audience() -> None:
    with pytest.raises(AppError) as caught:
        _service().verify(_token(_payload(aud="rag-other")))

    assert caught.value.code == ErrorCode.INVALID_TOKEN


def test_verify_rejects_expired_token() -> None:
    now = int(time.time())
    with pytest.raises(AppError) as caught:
        _service().verify(_token(_payload(exp=now - 120, nbf=now - 130)))

    assert caught.value.code == ErrorCode.INVALID_TOKEN


def test_verify_rejects_not_yet_valid_token() -> None:
    now = int(time.time())
    with pytest.raises(AppError) as caught:
        _service().verify(_token(_payload(nbf=now + 120, exp=now + 300)))

    assert caught.value.code == ErrorCode.INVALID_TOKEN


def test_verify_accepts_a_token_within_the_clock_skew_leeway() -> None:
    now = int(time.time())
    expired_but_within_leeway = _token(_payload(exp=now - 30, nbf=now - 40))

    claims = _service().verify(expired_but_within_leeway)

    assert claims.sub == "u-1042"


def test_verify_accepts_a_not_yet_valid_token_within_the_clock_skew_leeway() -> None:
    now = int(time.time())

    claims = _service().verify(_token(_payload(nbf=now + 30, exp=now + 300)))

    assert claims.sub == "u-1042"


def test_clock_skew_leeway_is_configurable() -> None:
    now = int(time.time())
    service = _service(_settings(oidc_clock_skew_seconds=0))

    with pytest.raises(AppError) as caught:
        service.verify(_token(_payload(exp=now - 30, nbf=now - 40)))

    assert caught.value.code == ErrorCode.INVALID_TOKEN


def test_verify_requires_azp_claim() -> None:
    payload = _payload()
    del payload["azp"]

    with pytest.raises(AppError) as caught:
        _service().verify(_token(payload))

    assert caught.value.code == ErrorCode.INVALID_TOKEN


def test_verify_rejects_unlisted_azp() -> None:
    with pytest.raises(AppError) as caught:
        _service().verify(_token(_payload(azp="rag-unknown")))

    assert caught.value.code == ErrorCode.INVALID_TOKEN


def test_verify_rejects_invalid_signature() -> None:
    with pytest.raises(AppError) as caught:
        _service().verify(_token(key=OTHER_PRIVATE_KEY))

    assert caught.value.code == ErrorCode.INVALID_TOKEN


def test_verify_rejects_algorithm_confusion() -> None:
    token = jwt.encode(
        _payload(),
        "symmetric-secret-key-that-is-at-least-32-bytes",
        algorithm="HS256",
    )

    with pytest.raises(AppError) as caught:
        _service().verify(token)

    assert caught.value.code == ErrorCode.INVALID_TOKEN


def test_verify_requires_configured_audience() -> None:
    jwks = FakeJwksClient(PUBLIC_KEY)
    service = _service(_settings(oidc_audience=None), jwks)

    with pytest.raises(AppError) as caught:
        service.verify(_token())

    assert caught.value.code == ErrorCode.CONFIGURATION
    assert jwks.calls == 0


def test_verify_failures_do_not_leak_the_token() -> None:
    token = _token(_payload(aud="rag-other"))

    with pytest.raises(AppError) as caught:
        _service().verify(token)

    assert token not in str(caught.value)
    assert token not in repr(caught.value.to_log_fields())


def test_verify_async_uses_the_same_rules() -> None:
    service = _service()

    claims = asyncio.run(service.verify_async(_token()))

    assert claims.sub == "u-1042"


def test_entitlements_fail_closed_when_groups_are_empty() -> None:
    entitlements = Entitlements(
        user_id="u-1", tenant="acme", roles=frozenset({"user"}), groups=frozenset()
    )

    assert entitlements.can_access(["/acme/geneva"]) is False
    assert entitlements.can_access([]) is False


def test_entitlements_allow_matching_group_only() -> None:
    entitlements = Entitlements(
        user_id="u-1",
        tenant="acme",
        roles=frozenset({"user"}),
        groups=frozenset({"/acme/geneva"}),
    )

    assert entitlements.can_access(["/acme/geneva"]) is True
    assert entitlements.can_access(["/acme/zurich"]) is False


def test_claims_entitlements_require_tenant() -> None:
    claims = Claims.model_validate(_payload(tenant=None))

    with pytest.raises(AppError) as caught:
        claims.entitlements()

    assert caught.value.code == ErrorCode.ENTITLEMENT_MISSING
    assert caught.value.is_permanent


@respx.mock
def test_exchange_token_posts_rfc8693_request() -> None:
    route = respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(
            200, json={"access_token": "exchanged-token", "expires_in": 900}
        )
    )

    async def run() -> str:
        async with httpx.AsyncClient() as client:
            service = AuthService(
                _settings(), jwks_client=FakeJwksClient(PUBLIC_KEY), http_client=client
            )
            return await service.exchange_token("subject-token", audience="rag-file-service")

    assert asyncio.run(run()) == "exchanged-token"
    assert route.called
    request = route.calls.last.request
    form = parse_qs(request.content.decode())
    assert form["grant_type"] == ["urn:ietf:params:oauth:grant-type:token-exchange"]
    assert form["subject_token"] == ["subject-token"]
    assert form["subject_token_type"] == ["urn:ietf:params:oauth:token-type:access_token"]
    assert form["requested_token_type"] == ["urn:ietf:params:oauth:token-type:access_token"]
    assert form["audience"] == ["rag-file-service"]
    assert form["client_id"] == ["rag-file-service"]
    assert form["client_secret"] == ["test-client-secret"]


@respx.mock
def test_service_token_posts_client_credentials() -> None:
    route = respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(200, json={"access_token": "service-token"})
    )

    async def run() -> str:
        async with httpx.AsyncClient() as client:
            service = AuthService(
                _settings(), jwks_client=FakeJwksClient(PUBLIC_KEY), http_client=client
            )
            return await service.service_token(audience="rag-ingest", scope="ingest")

    assert asyncio.run(run()) == "service-token"
    form = parse_qs(route.calls.last.request.content.decode())
    assert form["grant_type"] == ["client_credentials"]
    assert form["audience"] == ["rag-ingest"]
    assert form["scope"] == ["ingest"]


@respx.mock
def test_exchange_token_4xx_is_a_permanent_error() -> None:
    respx.post(TOKEN_URL).mock(return_value=httpx.Response(400, json={"error": "invalid_grant"}))

    async def run() -> None:
        async with httpx.AsyncClient() as client:
            service = AuthService(
                _settings(), jwks_client=FakeJwksClient(PUBLIC_KEY), http_client=client
            )
            await service.exchange_token("subject-token", audience="rag-file-service")

    with pytest.raises(AppError) as caught:
        asyncio.run(run())

    assert caught.value.code == ErrorCode.INVALID_TOKEN
    assert caught.value.is_permanent


@respx.mock
def test_exchange_token_5xx_is_a_transient_error() -> None:
    respx.post(TOKEN_URL).mock(return_value=httpx.Response(503))

    async def run() -> None:
        async with httpx.AsyncClient() as client:
            service = AuthService(
                _settings(), jwks_client=FakeJwksClient(PUBLIC_KEY), http_client=client
            )
            await service.exchange_token("subject-token", audience="rag-file-service")

    with pytest.raises(AppError) as caught:
        asyncio.run(run())

    assert caught.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert caught.value.is_transient


@respx.mock
def test_network_failure_is_a_transient_error() -> None:
    respx.post(TOKEN_URL).mock(side_effect=httpx.ConnectError("no route"))

    async def run() -> None:
        async with httpx.AsyncClient() as client:
            service = AuthService(
                _settings(), jwks_client=FakeJwksClient(PUBLIC_KEY), http_client=client
            )
            await service.service_token()

    with pytest.raises(AppError) as caught:
        asyncio.run(run())

    assert caught.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert caught.value.is_transient


@respx.mock
def test_malformed_token_response_is_a_transient_error() -> None:
    respx.post(TOKEN_URL).mock(return_value=httpx.Response(200, json={"expires_in": 300}))

    async def run() -> None:
        async with httpx.AsyncClient() as client:
            service = AuthService(
                _settings(), jwks_client=FakeJwksClient(PUBLIC_KEY), http_client=client
            )
            await service.service_token()

    with pytest.raises(AppError) as caught:
        asyncio.run(run())

    assert caught.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert caught.value.is_transient


def test_exchange_requires_client_credentials() -> None:
    service = _service(_settings(oidc_client_id=None, oidc_client_secret=None))

    with pytest.raises(AppError) as caught:
        asyncio.run(service.service_token())

    assert caught.value.code == ErrorCode.CONFIGURATION
