"""Black-box authorizer flows: service and policy entry points with a fake JWKS repository.

The JWKS client is the repository boundary; the real ``AuthService``,
``AuthorizerService``, ``ResultCache``, and IAM policy builders run unchanged.
No network and no live stack: these are unit tests.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from rag.authorizer import main as main_module
from rag.authorizer.cache import ResultCache
from rag.authorizer.models import AuthorizedCaller
from rag.authorizer.service import AuthorizerService
from rag.commons.auth import AuthService
from rag.commons.errors import ErrorCode
from rag.commons.settings import Settings

ISSUER = "http://localhost:8080/realms/rag"
AUDIENCE = "rag-bff"


@dataclass
class FakeJwksRepository:
    """The repository boundary: no HTTP, just a deterministic signing key."""

    key: Any
    calls: int = 0
    requested_tokens: list[str] = field(default_factory=list)

    def get_signing_key_from_jwt(self, token: str) -> SimpleNamespace:
        self.calls += 1
        self.requested_tokens.append(token)
        return SimpleNamespace(key=self.key)


PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC_KEY = PRIVATE_KEY.public_key()


def _settings() -> Settings:
    return Settings(
        oidc_issuer=ISSUER,
        oidc_jwks_url=f"{ISSUER}/protocol/openid-connect/certs",
        oidc_audience=AUDIENCE,
    )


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
    return jwt.encode(
        payload or _payload(),
        key,
        algorithm="RS256",
        headers={"kid": "k1"},
    )


def _service(
    jwks: FakeJwksRepository | None = None,
) -> tuple[AuthorizerService, FakeJwksRepository]:
    repository = jwks or FakeJwksRepository(PUBLIC_KEY)
    service = AuthorizerService(
        AuthService(_settings(), jwks_client=repository),
        cache=ResultCache(ttl_seconds=60),
    )
    return service, repository


def _event(
    token: str | None,
    *,
    resource: str = "/documents",
    method: str = "GET",
) -> dict[str, Any]:
    method_arn = (
        "arn:aws:execute-api:eu-central-1:123456789012:api123/local/"
        f"{method}/{resource.lstrip('/')}"
    )
    headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
    return {
        "type": "REQUEST",
        "methodArn": method_arn,
        "resource": resource,
        "path": resource,
        "httpMethod": method,
        "headers": headers,
        "requestContext": {"requestId": "req-black-box", "stage": "local"},
    }


def _call_handler(
    monkeypatch: pytest.MonkeyPatch,
    service: AuthorizerService,
    event: dict[str, Any],
) -> dict[str, Any]:
    monkeypatch.setattr(main_module, "_service", service)
    return main_module.lambda_handler(event, None)


def _statement(response: dict[str, Any]) -> dict[str, Any]:
    return response["policyDocument"]["Statement"][0]


def test_valid_token_returns_an_allow_policy_with_caller_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _ = _service()

    response = _call_handler(monkeypatch, service, _event(_token()))

    assert response["principalId"] == "u-1042"
    assert _statement(response)["Effect"] == "Allow"
    assert response["context"] == {
        "userId": "u-1042",
        "tenant": "acme",
        "groups": json.dumps(["/acme/geneva"]),
        "roles": json.dumps(["user"]),
        "scope": "openid profile",
        "azp": "rag-web",
    }


def test_missing_token_returns_a_generic_deny_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, jwks = _service()

    response = _call_handler(monkeypatch, service, _event(None))

    assert response["principalId"] == "anonymous"
    assert _statement(response)["Effect"] == "Deny"
    assert "context" not in response
    assert jwks.calls == 0


def test_wrong_audience_returns_a_generic_deny_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, jwks = _service()

    response = _call_handler(
        monkeypatch,
        service,
        _event(_token(_payload(aud="rag-other"))),
    )

    assert _statement(response)["Effect"] == "Deny"
    assert "context" not in response
    assert jwks.calls == 1


def test_service_caches_an_allow_at_the_repository_boundary() -> None:
    service, jwks = _service()
    event = main_module.AuthorizerEvent.model_validate(_event(_token()))

    first = service.authorize(event)
    second = service.authorize(event)

    assert first.allowed is True
    assert second.allowed is True
    assert first.caller == AuthorizedCaller(
        user_id="u-1042",
        tenant="acme",
        groups=("/acme/geneva",),
        roles=("user",),
        scope="openid profile",
        azp="rag-web",
    )
    assert jwks.calls == 1


def test_bad_signature_is_denied_without_caching_the_denial() -> None:
    service, jwks = _service()
    event = main_module.AuthorizerEvent.model_validate(_event(_token(key=OTHER_PRIVATE_KEY)))

    first = service.authorize(event)
    second = service.authorize(event)

    assert first.allowed is False
    assert first.reason == ErrorCode.INVALID_TOKEN
    assert second.allowed is False
    assert jwks.calls == 2
