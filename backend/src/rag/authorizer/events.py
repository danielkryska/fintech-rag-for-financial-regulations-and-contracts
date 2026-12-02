"""Representation: the API Gateway REST REQUEST authorizer event.

The DTO models the documented event fields and rejects anything else
(``extra=forbid``). A missing token, a malformed event, or a non-Bearer scheme
is denied by the business layer; the event itself never raises to API Gateway.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

REQUEST_TYPE = "REQUEST"
_AUTHORIZATION_HEADER = "authorization"
_MIN_METHOD_ARN_PARTS = 6
_MIN_METHOD_ARN_SEGMENTS = 4


def _normalise_resource(resource: str) -> str:
    value = resource.strip()
    if not value:
        return "/"
    if not value.startswith("/"):
        value = f"/{value}"
    if len(value) > 1:
        value = value.rstrip("/")
    return value


def parse_method_arn(method_arn: str) -> tuple[str, str] | None:
    """Return ``(METHOD, /resource)`` from an execute-api method ARN."""
    parts = method_arn.split(":", 5)
    if len(parts) < _MIN_METHOD_ARN_PARTS or parts[0] != "arn" or parts[2] != "execute-api":
        return None
    segments = parts[5].split("/", 3)
    if len(segments) < _MIN_METHOD_ARN_SEGMENTS:
        return None
    method = segments[2].strip().upper()
    if not method:
        return None
    return method, _normalise_resource(segments[3])


class AuthorizerEvent(BaseModel):
    """A REST API REQUEST authorizer invocation."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    type: str = REQUEST_TYPE
    method_arn: str = Field(alias="methodArn")
    resource: str | None = None
    path: str | None = None
    http_method: str | None = Field(default=None, alias="httpMethod")
    headers: dict[str, str] = Field(default_factory=dict)
    multi_value_headers: dict[str, list[str]] = Field(
        default_factory=dict, alias="multiValueHeaders"
    )
    query_string_parameters: dict[str, str] | None = Field(
        default=None, alias="queryStringParameters"
    )
    multi_value_query_string_parameters: dict[str, list[str]] | None = Field(
        default=None, alias="multiValueQueryStringParameters"
    )
    path_parameters: dict[str, str] | None = Field(default=None, alias="pathParameters")
    stage_variables: dict[str, str] | None = Field(default=None, alias="stageVariables")
    request_context: dict[str, Any] | None = Field(default=None, alias="requestContext")
    body: str | None = None
    is_base64_encoded: bool | None = Field(default=None, alias="isBase64Encoded")
    identity_source: str | None = Field(default=None, alias="identitySource")

    def bearer_token(self) -> str | None:
        """Return the Bearer token from the Authorization header, if present."""
        raw: str | None = None
        for name, value in self.headers.items():
            if name.casefold() == _AUTHORIZATION_HEADER:
                raw = value.strip()
                break
        if not raw:
            return None
        scheme, _, token = raw.partition(" ")
        if scheme.casefold() != "bearer":
            return None
        return token.strip() or None

    def route(self) -> tuple[str, str] | None:
        """Return ``(METHOD, /resource)``, falling back to the method ARN."""
        method = (self.http_method or "").strip().upper()
        resource = self.resource
        if not method or not resource:
            parsed = parse_method_arn(self.method_arn)
            if parsed is None:
                return None
            parsed_method, parsed_resource = parsed
            method = method or parsed_method
            resource = resource or parsed_resource
        return method, _normalise_resource(resource)
