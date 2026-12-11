from __future__ import annotations

import io
import json
import logging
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
from rag.commons.telemetry import JsonFormatter, add_deny_list_filter

ISSUER = "http://localhost:8080/realms/rag"
AUDIENCE = "rag-bff"
ALLOWED_AZP = frozenset({"rag-web", "rag-eval-user"})
_MISSING = object()


@dataclass
class FakeJwksClient:
    key: Any
    calls: int = 0
    requested_tokens: list[str] = field(default_factory=list)

    def get_signing_key_from_jwt(self, token: str) -> SimpleNamespace:
        self.calls += 1
        self.requested_tokens.append(token)
        return SimpleNamespace(key=self.key)


class FakeClock:
    def __init__(self, now: float = 1_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _private_key() -> Any:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


PRIVATE_KEY = _private_key()
OTHER_PRIVATE_KEY = _private_key()
PUBLIC_KEY = PRIVATE_KEY.public_key()
OTHER_PUBLIC_KEY = OTHER_PRIVATE_KEY.public_key()


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "oidc_issuer": ISSUER,
        "oidc_jwks_url": f"{ISSUER}/protocol/openid-connect/certs",
        "oidc_audience": AUDIENCE,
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


def _token(
    payload: dict[str, Any] | None = None,
    key: Any = PRIVATE_KEY,
    algorithm: str = "RS256",
) -> str:
    return jwt.encode(
        payload or _payload(),
        key,
        algorithm=algorithm,
        headers={"kid": "k1"},
    )


def _with_changed_signature(token: str) -> str:
    """Flip the first byte of the signature; padding-only edits would not."""
    header, payload, signature = token.split(".")
    replacement = "A" if signature[0] != "A" else "B"
    return f"{header}.{payload}.{replacement}{signature[1:]}"


def _authorizer(
    *,
    jwks: FakeJwksClient | None = None,
    clock: FakeClock | None = None,
) -> tuple[AuthorizerService, FakeJwksClient, FakeClock]:
    resolved_clock = clock or FakeClock()
    resolved_jwks = jwks or FakeJwksClient(PUBLIC_KEY)
    auth = AuthService(_settings(), jwks_client=resolved_jwks)
    cache = ResultCache(ttl_seconds=60, clock=resolved_clock)
    return AuthorizerService(auth, cache=cache), resolved_jwks, resolved_clock


def _method_arn(method: str = "GET", resource: str = "/documents") -> str:
    return (
        "arn:aws:execute-api:eu-central-1:123456789012:api123/local/"
        f"{method}/{resource.lstrip('/')}"
    )


def _event_payload(  # noqa: PLR0913 - a test helper mirroring the event shape
    token: object = _MISSING,
    *,
    header: str = "Authorization",
    scheme: str = "Bearer",
    method: str = "GET",
    resource: str = "/documents",
    method_arn: str | None = None,
    event_type: str = "REQUEST",
) -> dict[str, Any]:
    headers: dict[str, str] = {}
    if token is not _MISSING:
        headers[header] = f"{scheme} {token}" if scheme else str(token)
    return {
        "type": event_type,
        "methodArn": method_arn or _method_arn(method, resource),
        "resource": resource,
        "path": resource,
        "httpMethod": method,
        "headers": headers,
        "requestContext": {"requestId": "req-1", "stage": "local"},
    }


def _event(token: object = _MISSING, **overrides: Any) -> Any:
    return main_module.AuthorizerEvent.model_validate(_event_payload(token, **overrides))


def _call_handler(
    monkeypatch: pytest.MonkeyPatch,
    service: AuthorizerService,
    event: dict[str, Any],
) -> dict[str, Any]:
    monkeypatch.setattr(main_module, "_service", service)
    return main_module.lambda_handler(event, None)


def _statement(response: dict[str, Any]) -> dict[str, Any]:
    return response["policyDocument"]["Statement"][0]


def test_missing_authorization_header_is_denied() -> None:
    service, jwks, _ = _authorizer()

    decision = service.authorize(_event())

    assert decision.allowed is False
    assert decision.reason == ErrorCode.INVALID_TOKEN
    assert jwks.calls == 0


def test_non_bearer_scheme_is_denied() -> None:
    service, jwks, _ = _authorizer()

    decision = service.authorize(_event(_token(), scheme="Basic"))

    assert decision.allowed is False
    assert decision.reason == ErrorCode.INVALID_TOKEN
    assert jwks.calls == 0


def test_empty_bearer_token_is_denied() -> None:
    service, _, _ = _authorizer()

    decision = service.authorize(_event("", scheme="Bearer"))

    assert decision.allowed is False
    assert decision.reason == ErrorCode.INVALID_TOKEN


def test_bad_signature_is_denied() -> None:
    service, _, _ = _authorizer()

    decision = service.authorize(_event(_token(key=OTHER_PRIVATE_KEY)))

    assert decision.allowed is False
    assert decision.reason == ErrorCode.INVALID_TOKEN


def test_changed_signature_returns_a_deny_policy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _ = _authorizer()
    tampered = _with_changed_signature(_token())

    response = _call_handler(monkeypatch, service, _event_payload(tampered))

    assert response["principalId"] == "anonymous"
    assert _statement(response)["Effect"] == "Deny"
    assert _statement(response)["Resource"] == _method_arn()
    assert "context" not in response


def test_algorithm_confusion_is_denied() -> None:
    service, _, _ = _authorizer()
    token = jwt.encode(
        _payload(),
        "symmetric-secret-key-that-is-at-least-32-bytes",
        algorithm="HS256",
    )

    decision = service.authorize(_event(token))

    assert decision.allowed is False
    assert decision.reason == ErrorCode.INVALID_TOKEN


def test_wrong_issuer_is_denied() -> None:
    service, _, _ = _authorizer()

    decision = service.authorize(_event(_token(_payload(iss="https://evil.example/realms/rag"))))

    assert decision.allowed is False
    assert decision.reason == ErrorCode.INVALID_TOKEN


def test_wrong_audience_is_denied() -> None:
    service, _, _ = _authorizer()

    decision = service.authorize(_event(_token(_payload(aud="rag-other"))))

    assert decision.allowed is False
    assert decision.reason == ErrorCode.INVALID_TOKEN


def test_expired_token_is_denied() -> None:
    now = int(time.time())
    service, _, _ = _authorizer()

    decision = service.authorize(_event(_token(_payload(exp=now - 120, nbf=now - 130))))

    assert decision.allowed is False
    assert decision.reason == ErrorCode.INVALID_TOKEN


def test_not_yet_valid_token_is_denied() -> None:
    now = int(time.time())
    service, _, _ = _authorizer()

    decision = service.authorize(_event(_token(_payload(nbf=now + 120, exp=now + 300))))

    assert decision.allowed is False
    assert decision.reason == ErrorCode.INVALID_TOKEN


def test_token_within_the_clock_skew_leeway_is_allowed() -> None:
    now = int(time.time())
    service, _, _ = _authorizer()

    decision = service.authorize(_event(_token(_payload(exp=now - 30, nbf=now - 40))))

    assert decision.allowed is True


def test_token_beyond_the_clock_skew_leeway_is_denied() -> None:
    now = int(time.time())
    service, _, _ = _authorizer()

    decision = service.authorize(_event(_token(_payload(exp=now - 120, nbf=now - 130))))

    assert decision.allowed is False
    assert decision.reason == ErrorCode.INVALID_TOKEN


def test_missing_azp_is_denied() -> None:
    payload = _payload()
    del payload["azp"]
    service, _, _ = _authorizer()

    decision = service.authorize(_event(_token(payload)))

    assert decision.allowed is False
    assert decision.reason == ErrorCode.INVALID_TOKEN


def test_disallowed_azp_is_denied() -> None:
    service, _, _ = _authorizer()

    decision = service.authorize(_event(_token(_payload(azp="rag-unknown"))))

    assert decision.allowed is False
    assert decision.reason == ErrorCode.INVALID_TOKEN


def test_missing_tenant_is_denied() -> None:
    service, _, _ = _authorizer()

    decision = service.authorize(_event(_token(_payload(tenant=None))))

    assert decision.allowed is False
    assert decision.reason == ErrorCode.ENTITLEMENT_MISSING


def test_unknown_route_is_denied() -> None:
    service, jwks, _ = _authorizer()

    decision = service.authorize(_event(_token(), resource="/secrets"))

    assert decision.allowed is False
    assert decision.reason == ErrorCode.FORBIDDEN
    assert jwks.calls == 0


def test_non_request_event_type_is_denied() -> None:
    service, jwks, _ = _authorizer()

    decision = service.authorize(_event(_token(), event_type="TOKEN"))

    assert decision.allowed is False
    assert decision.reason == ErrorCode.FORBIDDEN
    assert jwks.calls == 0


def test_valid_token_yields_the_caller_from_the_signed_claims() -> None:
    service, _, _ = _authorizer()

    decision = service.authorize(_event(_token()))

    assert decision.allowed is True
    assert decision.caller == AuthorizedCaller(
        user_id="u-1042",
        tenant="acme",
        groups=("/acme/geneva",),
        roles=("user",),
        scope="openid profile",
        azp="rag-web",
    )


def test_authorizer_does_not_decide_entitlements() -> None:
    service, _, _ = _authorizer()
    payload = _payload(groups=[], roles=[])

    decision = service.authorize(_event(_token(payload)))

    assert decision.allowed is True
    assert decision.caller is not None
    assert decision.caller.groups == ()
    assert decision.caller.roles == ()


def test_entitlement_claims_are_passed_through_unmodified() -> None:
    service, _, _ = _authorizer()
    payload = _payload(
        groups=["/acme/zurich", "/acme/geneva"],
        roles=["user", "records-admin"],
    )

    decision = service.authorize(_event(_token(payload)))

    assert decision.allowed is True
    assert decision.caller is not None
    assert decision.caller.groups == ("/acme/zurich", "/acme/geneva")
    assert decision.caller.roles == ("user", "records-admin")


def test_route_is_parsed_from_the_method_arn_when_fields_are_absent() -> None:
    service, _, _ = _authorizer()
    event = {
        "type": "REQUEST",
        "methodArn": _method_arn("GET", "/documents/{docId}"),
        "headers": {"Authorization": f"Bearer {_token()}"},
    }

    decision = service.authorize(main_module.AuthorizerEvent.model_validate(event))

    assert decision.allowed is True


def test_retry_route_is_allowed() -> None:
    service, _, _ = _authorizer()

    decision = service.authorize(
        _event(_token(), method="POST", resource="/documents/{docId}/retry")
    )
    from_arn = service.authorize(
        main_module.AuthorizerEvent.model_validate(
            {
                "type": "REQUEST",
                "methodArn": _method_arn("POST", "/documents/{docId}/retry"),
                "headers": {"Authorization": f"Bearer {_token()}"},
            }
        )
    )

    assert decision.allowed is True
    assert from_arn.allowed is True


def test_chat_routes_are_allowed() -> None:
    service, _, _ = _authorizer()
    routes = (
        ("POST", "/questions"),
        ("POST", "/feedback"),
        ("GET", "/chunks/{chunkId}"),
    )

    for method, resource in routes:
        decision = service.authorize(_event(_token(), method=method, resource=resource))
        assert decision.allowed is True, f"{method} {resource}"
        assert decision.caller is not None


def test_lowercase_authorization_header_is_accepted() -> None:
    service, _, _ = _authorizer()

    decision = service.authorize(_event(_token(), header="authorization"))

    assert decision.allowed is True


def test_cache_hit_within_60_seconds_verifies_once() -> None:
    service, jwks, _ = _authorizer()
    event = _event(_token())

    first = service.authorize(event)
    second = service.authorize(event)

    assert first.allowed is True
    assert second.allowed is True
    assert jwks.calls == 1


def test_cache_does_not_share_entries_between_tokens() -> None:
    service, jwks, _ = _authorizer()
    first_token = _token(_payload(sub="u-1"))
    second_token = _token(_payload(sub="u-2"))

    service.authorize(_event(first_token))
    service.authorize(_event(second_token))

    assert jwks.calls == 2


def test_cache_does_not_share_entries_between_routes() -> None:
    service, jwks, _ = _authorizer()
    token = _token()

    service.authorize(_event(token, method="GET", resource="/documents"))
    service.authorize(_event(token, method="GET", resource="/documents/{docId}"))

    assert jwks.calls == 2


def test_cache_entry_lapses_after_60_seconds() -> None:
    service, jwks, clock = _authorizer()
    event = _event(_token())

    service.authorize(event)
    clock.advance(60.1)
    service.authorize(event)

    assert jwks.calls == 2


def test_cache_never_extends_a_token_past_its_expiry() -> None:
    service, jwks, clock = _authorizer()
    now = int(time.time())
    event = _event(_token(_payload(exp=now + 30)))

    service.authorize(event)
    clock.advance(31)
    service.authorize(event)

    assert jwks.calls == 2


def test_revoked_key_is_rejected_once_the_cache_lapses() -> None:
    service, jwks, clock = _authorizer()
    event = _event(_token())

    first = service.authorize(event)
    jwks.key = OTHER_PUBLIC_KEY
    clock.advance(60.1)
    second = service.authorize(event)

    assert first.allowed is True
    assert second.allowed is False
    assert second.reason == ErrorCode.INVALID_TOKEN
    assert jwks.calls == 2


def test_build_service_uses_the_jwks_repository_and_json_logs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    class FakeJwksRepository:
        def __init__(self, uri: str, **kwargs: Any) -> None:
            captured["uri"] = uri
            captured["lifespan"] = kwargs["lifespan"]

    def fake_setup_logging(level: str, *, json_output: bool = False) -> None:
        captured["log_level"] = level
        captured["json_output"] = json_output

    monkeypatch.setattr(main_module, "JwksRepository", FakeJwksRepository)
    monkeypatch.setattr(main_module, "setup_logging", fake_setup_logging)

    main_module.build_service(_settings())

    assert captured == {
        "uri": f"{ISSUER}/protocol/openid-connect/certs",
        "lifespan": 600,
        "log_level": "INFO",
        "json_output": True,
    }


def test_handler_returns_an_allow_policy_with_caller_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _ = _authorizer()
    event = _event_payload(_token())

    response = _call_handler(monkeypatch, service, event)

    statement = _statement(response)
    assert response["principalId"] == "u-1042"
    assert statement == {
        "Action": "execute-api:Invoke",
        "Effect": "Allow",
        "Resource": event["methodArn"],
    }
    assert response["context"] == {
        "userId": "u-1042",
        "tenant": "acme",
        "groups": json.dumps(["/acme/geneva"]),
        "roles": json.dumps(["user"]),
        "scope": "openid profile",
        "azp": "rag-web",
    }


def test_handler_returns_a_deny_policy_without_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _ = _authorizer()
    event = _event_payload(_token(_payload(aud="rag-other")))

    response = _call_handler(monkeypatch, service, event)

    assert response["principalId"] == "anonymous"
    assert _statement(response)["Effect"] == "Deny"
    assert _statement(response)["Resource"] == event["methodArn"]
    assert "context" not in response


def test_handler_denies_a_malformed_event(monkeypatch: pytest.MonkeyPatch) -> None:
    service, _, _ = _authorizer()

    response = _call_handler(monkeypatch, service, {"type": "REQUEST"})

    assert _statement(response)["Effect"] == "Deny"
    assert _statement(response)["Resource"] == "*"


def test_handler_fails_closed_when_the_service_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class ExplodingService:
        def authorize(self, event: Any) -> Any:
            raise RuntimeError("boom")

    token = _token()
    response = _call_handler(monkeypatch, ExplodingService(), _event_payload(token))  # type: ignore[arg-type]

    assert _statement(response)["Effect"] == "Deny"


def test_handler_never_logs_the_token(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    service, _, _ = _authorizer()
    token = _token()

    with caplog.at_level(logging.INFO, logger=main_module.__name__):
        _call_handler(monkeypatch, service, _event_payload(token))

    record = next(item for item in caplog.records if item.name == main_module.__name__)
    assert record.decision == "allow"
    assert record.request_id == "req-1"
    assert token not in caplog.text
    assert token not in str(record.__dict__)
    assert "authorization" not in {key.casefold() for key in record.__dict__}


def test_handler_emits_a_structured_json_log_line(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _ = _authorizer()
    token = _token()
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    add_deny_list_filter(handler)
    logger = logging.getLogger(main_module.__name__)
    previous_level = logger.level
    previous_propagate = logger.propagate
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        _call_handler(monkeypatch, service, _event_payload(token))
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)
        logger.propagate = previous_propagate

    line = stream.getvalue().strip()
    payload = json.loads(line)
    assert payload["event"] == "authorizer_decision"
    assert payload["decision"] == "allow"
    assert payload["route"] == "GET /documents"
    assert payload["reason"] == "OK"
    assert payload["request_id"] == "req-1"
    assert isinstance(payload["latency_ms"], float)
    assert payload["stage"] == "authorizer"
    assert payload["tenant"] == "acme"
    assert token not in stream.getvalue()
    assert "authorization" not in {key.casefold() for key in payload}


def test_handler_logs_the_document_id_at_the_authorizer_boundary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, _, _ = _authorizer()
    event = _event_payload(_token(), method="GET", resource="/documents/{docId}")
    event["pathParameters"] = {"docId": "doc-7"}
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    add_deny_list_filter(handler)
    logger = logging.getLogger(main_module.__name__)
    previous_level = logger.level
    previous_propagate = logger.propagate
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        _call_handler(monkeypatch, service, event)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)
        logger.propagate = previous_propagate

    payload = json.loads(stream.getvalue().strip())
    assert payload["stage"] == "authorizer"
    assert payload["docId"] == "doc-7"
    assert payload["tenant"] == "acme"
