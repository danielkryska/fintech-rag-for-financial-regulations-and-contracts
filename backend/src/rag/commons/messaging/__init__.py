"""Queue DTOs, SQS message parsing, and trace-context message attributes."""

from __future__ import annotations

from pydantic.alias_generators import to_camel

from rag.commons.messaging.camel import CamelModel
from rag.commons.messaging.messages import (
    AUTHORIZATION_ATTRIBUTE,
    TRACEPARENT_ATTRIBUTE,
    TRACESTATE_ATTRIBUTE,
    IncomingMessage,
    MessageParseError,
    OutgoingMessage,
    message_attributes,
)

__all__ = [
    "AUTHORIZATION_ATTRIBUTE",
    "TRACEPARENT_ATTRIBUTE",
    "TRACESTATE_ATTRIBUTE",
    "CamelModel",
    "IncomingMessage",
    "MessageParseError",
    "OutgoingMessage",
    "message_attributes",
    "to_camel",
]
