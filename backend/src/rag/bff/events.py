"""Representation: the API Gateway proxy event the question route reads.

Only the fields the route needs are modelled; the integration shape varies
between emulators. The authorizer already verified the token; this layer uses
the forwarded caller id and passes the raw token to the token exchange.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

QUESTIONS_ROUTE = "/questions"
CHUNK_RESOURCE = "/chunks/{chunkId}"
_CHUNK_SEGMENTS = 2


class ApiGatewayEvent(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    resource: str | None = None
    path: str | None = None
    http_method: str | None = Field(default=None, alias="httpMethod")
    headers: dict[str, str] = Field(default_factory=dict)
    path_parameters: dict[str, str] | None = Field(default=None, alias="pathParameters")
    query_string_parameters: dict[str, Any] | None = Field(
        default=None, alias="queryStringParameters"
    )
    request_context: dict[str, Any] | None = Field(default=None, alias="requestContext")
    body: str | None = None
    is_base64_encoded: bool = Field(default=False, alias="isBase64Encoded")

    def route_method(self) -> str:
        return (self.http_method or "").strip().upper()

    def route_resource(self) -> str:
        if self.resource:
            resource = _normalise(self.resource)
            if resource.startswith("/chunks/") and self.chunk_id():
                return CHUNK_RESOURCE
            return resource
        segments = [part for part in (self.path or "").split("/") if part]
        if len(segments) == _CHUNK_SEGMENTS and segments[0] == "chunks":
            return CHUNK_RESOURCE
        return "/" + "/".join(segments) if segments else "/"

    def chunk_id(self) -> str | None:
        if self.path_parameters:
            value = self.path_parameters.get("chunkId")
            if isinstance(value, str) and value:
                return value
        segments = [part for part in (self.path or "").split("/") if part]
        if len(segments) == _CHUNK_SEGMENTS and segments[0] == "chunks":
            return segments[1]
        return None

    def authorizer_user_id(self) -> str | None:
        value = self._authorizer_value("userId")
        return value if isinstance(value, str) and value else None

    def authorizer_tenant(self) -> str | None:
        value = self._authorizer_value("tenant")
        return value if isinstance(value, str) and value else None

    def authorizer_scope(self) -> str:
        value = self._authorizer_value("scope")
        if isinstance(value, str):
            return value
        if isinstance(value, (list, tuple)):
            return " ".join(str(item) for item in value)
        return ""

    def caller_token(self) -> str | None:
        authorization = _header(self.headers, "Authorization")
        if authorization is None:
            return None
        scheme, _, token = authorization.partition(" ")
        if scheme.casefold() != "bearer":
            return None
        return token.strip() or None

    def _authorizer_value(self, name: str) -> Any:
        context = self.request_context
        if not isinstance(context, dict):
            return None
        authorizer = context.get("authorizer")
        if not isinstance(authorizer, dict):
            return None
        return authorizer.get(name)


def _header(headers: dict[str, str], name: str) -> str | None:
    wanted = name.casefold()
    for key, value in headers.items():
        if str(key).casefold() == wanted:
            return str(value)
    return None


def _normalise(resource: str) -> str:
    value = resource.strip()
    if not value:
        return "/"
    if not value.startswith("/"):
        value = f"/{value}"
    if len(value) > 1:
        value = value.rstrip("/")
    return value
