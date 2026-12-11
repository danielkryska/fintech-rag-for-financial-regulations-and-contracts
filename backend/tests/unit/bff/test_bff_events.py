from __future__ import annotations

from rag.bff.events import ApiGatewayEvent


def test_route_resource_is_derived_from_the_path_when_absent() -> None:
    event = ApiGatewayEvent(path="/questions/")

    assert event.route_resource() == "/questions"


def test_route_method_is_upper_cased() -> None:
    event = ApiGatewayEvent(httpMethod="post")

    assert event.route_method() == "POST"


def test_the_bearer_token_is_read_case_insensitively() -> None:
    event = ApiGatewayEvent(headers={"authorization": "Bearer caller-token"})

    assert event.caller_token() == "caller-token"


def test_a_non_bearer_authorization_is_not_a_caller_token() -> None:
    event = ApiGatewayEvent(headers={"Authorization": "Basic abc"})

    assert event.caller_token() is None


def test_the_authorizer_scope_accepts_a_list() -> None:
    event = ApiGatewayEvent(
        requestContext={"authorizer": {"userId": "u-1", "scope": ["chat", "read"]}}
    )

    assert event.authorizer_user_id() == "u-1"
    assert event.authorizer_scope() == "chat read"


def test_a_missing_authorizer_has_no_caller_identity() -> None:
    event = ApiGatewayEvent(requestContext={"requestId": "req-1"})

    assert event.authorizer_user_id() is None
    assert event.authorizer_tenant() is None
    assert event.authorizer_scope() == ""
