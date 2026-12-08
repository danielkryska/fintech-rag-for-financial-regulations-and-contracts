from __future__ import annotations

import json

import pytest
from indexing_fakes import DOC_ID, event_body, make_event

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import MessageParseError
from rag.indexing_coordinator.messages import parse_file_processed_event


def test_a_full_eventbridge_envelope_is_parsed() -> None:
    event = parse_file_processed_event(event_body(make_event()))

    assert event.docId == DOC_ID
    assert event.version == 1
    assert event.tenant == "acme"
    assert event.manifestKey.endswith("/manifest.json")


def test_a_direct_event_body_is_accepted() -> None:
    event = parse_file_processed_event(event_body(make_event(), envelope=False))

    assert event.docId == DOC_ID


@pytest.mark.parametrize(
    "overrides",
    [{"source": "someone.else"}, {"detail_type": "Other"}],
)
def test_an_unexpected_envelope_identity_is_permanent(overrides: dict[str, object]) -> None:
    body = event_body(make_event(), **overrides)

    with pytest.raises(PermanentError) as caught:
        parse_file_processed_event(body)

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


@pytest.mark.parametrize(
    "body",
    ["not-json", json.dumps(["not", "an", "object"]), json.dumps({"detail": {}})],
)
def test_an_unparseable_body_is_a_message_parse_error(body: str) -> None:
    with pytest.raises(MessageParseError):
        parse_file_processed_event(body)
