"""Queue message wrappers shared by publishers and consumers.

The body is always a contract DTO. SQS message attributes carry the caller's
on-behalf-of token and the W3C trace context; the repository layer owns the
SQS calls, these types only describe what travels.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, TypeVar

from pydantic import BaseModel

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.telemetry import inject_trace_context

AUTHORIZATION_ATTRIBUTE = "Authorization"
TRACEPARENT_ATTRIBUTE = "traceparent"
TRACESTATE_ATTRIBUTE = "tracestate"

ModelT = TypeVar("ModelT", bound=BaseModel)


class MessageParseError(PermanentError):
    """The message body does not match its contract.

    The message is generic on purpose: the body may contain regulated content and
    must never be copied into an error or a log line.
    """

    def __init__(self, cause: BaseException | None = None) -> None:
        super().__init__(
            ErrorCode.VALIDATION_FAILED,
            "message body does not match its contract",
            cause=cause,
        )


@dataclass(frozen=True)
class OutgoingMessage:
    """One message a worker's unit of work intends to publish on commit."""

    queue: str
    body: BaseModel | Mapping[str, Any]
    group_id: str | None = None
    dedup_id: str | None = None
    attributes: Mapping[str, str] = field(default_factory=dict)

    def body_json(self) -> str:
        """Serialize the body using camelCase aliases."""
        if isinstance(self.body, BaseModel):
            return self.body.model_dump_json(by_alias=True)
        return json.dumps(dict(self.body), separators=(",", ":"))


@dataclass(frozen=True)
class IncomingMessage:
    """An SQS message normalized into transport-neutral fields."""

    message_id: str
    receipt_handle: str
    body: str
    attributes: Mapping[str, str] = field(default_factory=dict)
    receive_count: int = 1

    @classmethod
    def from_sqs(cls, raw: Mapping[str, Any]) -> IncomingMessage:
        """Normalize the dict returned by an aioboto3 ``receive_message`` call."""
        receive_count = _receive_count(raw)
        return cls(
            message_id=str(raw.get("MessageId", "")),
            receipt_handle=str(raw.get("ReceiptHandle", "")),
            body=str(raw.get("Body", "")),
            attributes=_attributes(raw.get("MessageAttributes")),
            receive_count=receive_count,
        )

    @property
    def authorization(self) -> str | None:
        """The raw ``Authorization`` attribute, without interpretation."""
        return self.attributes.get(AUTHORIZATION_ATTRIBUTE)

    @property
    def bearer_token(self) -> str | None:
        """The token from ``Authorization: Bearer <token>``, or ``None``."""
        value = self.authorization
        if value is None:
            return None
        scheme, _, token = value.partition(" ")
        if scheme.casefold() != "bearer" or not token:
            return None
        return token.strip() or None

    def parse_body(self, model: type[ModelT]) -> ModelT:
        """Validate the JSON body against ``model`` without logging the body."""
        try:
            return model.model_validate_json(self.body)
        except ValueError as exc:
            raise MessageParseError(exc) from exc


def message_attributes(token: str | None = None) -> dict[str, str]:
    """Build SQS string attributes for a publication.

    The current trace context is injected as ``traceparent``/``tracestate`` when
    there is an active span; the token travels as ``Authorization: Bearer ...``.
    """
    attributes = inject_trace_context()
    if token:
        attributes[AUTHORIZATION_ATTRIBUTE] = f"Bearer {token}"
    return attributes


def _attributes(raw: Any) -> dict[str, str]:
    if not isinstance(raw, Mapping):
        return {}
    attributes: dict[str, str] = {}
    for name, entry in raw.items():
        if not isinstance(entry, Mapping):
            continue
        value = entry.get("StringValue")
        if value is None:
            value = entry.get("BinaryValue")
        if value is not None:
            attributes[str(name)] = str(value)
    return attributes


def _receive_count(raw: Mapping[str, Any]) -> int:
    attributes = raw.get("Attributes")
    if not isinstance(attributes, Mapping):
        return 1
    value = attributes.get("ApproximateReceiveCount")
    if not isinstance(value, (str, int)):
        return 1
    try:
        return max(int(value), 1)
    except (TypeError, ValueError):
        return 1
