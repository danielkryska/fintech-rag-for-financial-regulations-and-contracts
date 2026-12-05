from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError
from pydantic.alias_generators import to_camel as pydantic_to_camel

from rag.commons.messaging import (
    AUTHORIZATION_ATTRIBUTE,
    CamelModel,
    IncomingMessage,
    MessageParseError,
    OutgoingMessage,
    message_attributes,
    to_camel,
)


class DocumentJob(CamelModel):
    doc_id: str
    version: int


def test_to_camel_converts_snake_case() -> None:
    assert to_camel is pydantic_to_camel
    assert to_camel("doc_id") == "docId"
    assert to_camel("acl_groups") == "aclGroups"
    assert to_camel("version") == "version"


def test_camel_model_accepts_alias_and_field_name() -> None:
    by_alias = DocumentJob.model_validate({"docId": "doc-1", "version": 1})
    by_name = DocumentJob.model_validate({"doc_id": "doc-1", "version": 1})

    assert by_alias == by_name
    assert by_alias.model_dump(by_alias=True) == {"docId": "doc-1", "version": 1}


def test_camel_model_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        DocumentJob.model_validate({"docId": "doc-1", "version": 1, "unexpected": True})


def test_message_attributes_include_authorization() -> None:
    attributes = message_attributes("obo-token")

    assert attributes[AUTHORIZATION_ATTRIBUTE] == "Bearer obo-token"


def test_message_attributes_without_token_have_no_authorization() -> None:
    attributes = message_attributes(None)

    assert AUTHORIZATION_ATTRIBUTE not in attributes


def test_incoming_message_parses_sqs_shape() -> None:
    raw: dict[str, Any] = {
        "MessageId": "m-1",
        "ReceiptHandle": "rh-1",
        "Body": '{"docId": "doc-1", "version": 2}',
        "Attributes": {"ApproximateReceiveCount": "2"},
        "MessageAttributes": {
            AUTHORIZATION_ATTRIBUTE: {
                "DataType": "String",
                "StringValue": "Bearer obo-token",
            },
            "traceparent": {
                "DataType": "String",
                "StringValue": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
            },
        },
    }

    message = IncomingMessage.from_sqs(raw)

    assert message.message_id == "m-1"
    assert message.receipt_handle == "rh-1"
    assert message.receive_count == 2
    assert message.bearer_token == "obo-token"
    assert message.attributes["traceparent"].startswith("00-")
    assert message.parse_body(DocumentJob) == DocumentJob(doc_id="doc-1", version=2)


def test_incoming_message_parses_the_lambda_event_casing() -> None:
    raw: dict[str, Any] = {
        "messageId": "m-1",
        "receiptHandle": "rh-1",
        "body": '{"docId": "doc-1", "version": 2}',
        "attributes": {"ApproximateReceiveCount": "3"},
        "messageAttributes": {
            AUTHORIZATION_ATTRIBUTE: {
                "dataType": "String",
                "stringValue": "Bearer obo-token",
            }
        },
    }

    message = IncomingMessage.from_sqs(raw)

    assert message.message_id == "m-1"
    assert message.receipt_handle == "rh-1"
    assert message.receive_count == 3
    assert message.bearer_token == "obo-token"
    assert message.parse_body(DocumentJob) == DocumentJob(doc_id="doc-1", version=2)


def test_incoming_message_defaults() -> None:
    message = IncomingMessage.from_sqs(
        {"MessageId": "m-1", "ReceiptHandle": "rh-1", "Body": '{"docId": "d", "version": 1}'}
    )

    assert message.receive_count == 1
    assert message.attributes == {}
    assert message.bearer_token is None


def test_incoming_message_rejects_malformed_body() -> None:
    message = IncomingMessage.from_sqs(
        {"MessageId": "m-1", "ReceiptHandle": "rh-1", "Body": "not-json"}
    )

    with pytest.raises(MessageParseError):
        message.parse_body(DocumentJob)


def test_incoming_message_rejects_invalid_dto() -> None:
    message = IncomingMessage.from_sqs(
        {"MessageId": "m-1", "ReceiptHandle": "rh-1", "Body": '{"docId": "d"}'}
    )

    with pytest.raises(MessageParseError):
        message.parse_body(DocumentJob)


def test_outgoing_message_is_frozen() -> None:
    message = OutgoingMessage(queue="q", body={"docId": "doc-1"})

    with pytest.raises(Exception):  # noqa: B017 - dataclass raises FrozenInstanceError
        message.queue = "other"  # type: ignore[misc]
