"""Representation: API Gateway proxy requests and raw-store registration events.

The API Gateway event models only the fields the routes read and ignores the rest
(the integration shape varies between emulators). The registration event accepts
both EventBridge ``Object Created`` envelopes (the drawing's path) and direct S3
notification records.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

HEALTH_RESOURCE = "/health"
_DOCUMENT_ITEM_SEGMENTS = 2
_RETRY_SEGMENTS = 3
_RETRY_RESOURCE = "/documents/{docId}/retry"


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

    def route_resource(self) -> str:
        if self.resource:
            resource = _normalise(self.resource)
            if resource.startswith("/documents/") and resource.endswith("/retry"):
                return _RETRY_RESOURCE
            if (
                resource.startswith("/documents/")
                and resource != "/documents/{docId}"
                and self.doc_id()
            ):
                return "/documents/{docId}"
            return resource
        segments = [part for part in (self.path or "").split("/") if part]
        if (
            len(segments) == _RETRY_SEGMENTS
            and segments[0] == "documents"
            and segments[2] == "retry"
        ):
            return _RETRY_RESOURCE
        if len(segments) == _DOCUMENT_ITEM_SEGMENTS and segments[0] == "documents":
            return "/documents/{docId}"
        return "/" + "/".join(segments) if segments else "/"

    def route_method(self) -> str:
        return (self.http_method or "").strip().upper()

    def authorizer_user_id(self) -> str | None:
        """Return the authorizer context ``userId`` (the verified ``sub``).

        ``groups``/``roles`` in the authorizer context are deliberately ignored:
        entitlements are resolved from the directory at query time (ADR-0011).
        """
        context = self._authorizer_context()
        value = context.get("userId") if context else None
        return value if isinstance(value, str) and value else None

    def query_parameters(self) -> dict[str, str]:
        return {
            str(name): str(value)
            for name, value in (self.query_string_parameters or {}).items()
            if isinstance(value, str)
        }

    def doc_id(self) -> str | None:
        if self.path_parameters:
            value = self.path_parameters.get("docId")
            if isinstance(value, str) and value:
                return value
        segments = [part for part in (self.path or "").split("/") if part]
        if len(segments) == _DOCUMENT_ITEM_SEGMENTS and segments[0] == "documents":
            return segments[1]
        if (
            len(segments) == _RETRY_SEGMENTS
            and segments[0] == "documents"
            and segments[2] == "retry"
        ):
            return segments[1]
        return None

    def _authorizer_context(self) -> dict[str, Any] | None:
        if not self.request_context:
            return None
        context = self.request_context.get("authorizer")
        return context if isinstance(context, dict) else None


class _Bucket(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str


class _Object(BaseModel):
    model_config = ConfigDict(extra="ignore")

    key: str
    size: int | None = None


class _EventBridgeDetail(BaseModel):
    model_config = ConfigDict(extra="ignore")

    bucket: _Bucket
    object: _Object


class _S3Entity(BaseModel):
    model_config = ConfigDict(extra="ignore")

    bucket: _Bucket
    object: _Object


class _DirectRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    s3: _S3Entity


class RegistrationEvent(BaseModel):
    model_config = ConfigDict(extra="ignore")

    detail: _EventBridgeDetail | None = None
    records: list[_DirectRecord] | None = Field(default=None, alias="Records")

    def object_key(self) -> str | None:
        if self.detail is not None:
            return self.detail.object.key
        if self.records:
            return self.records[0].s3.object.key
        return None

    def object_size(self) -> int | None:
        if self.detail is not None:
            return self.detail.object.size
        if self.records:
            return self.records[0].s3.object.size
        return None


def is_sqs_event(event: Any) -> bool:
    return isinstance(event, dict) and isinstance(event.get("Records"), list)


def _normalise(resource: str) -> str:
    value = resource.strip()
    if not value:
        return "/"
    if not value.startswith("/"):
        value = f"/{value}"
    if len(value) > 1:
        value = value.rstrip("/")
    return value
