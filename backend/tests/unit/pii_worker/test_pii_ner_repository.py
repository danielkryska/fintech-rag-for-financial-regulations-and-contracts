from __future__ import annotations

import asyncio
import json
import logging

import httpx
import pytest
import respx

from rag.commons.errors import ErrorCode, TransientError
from rag.pii_worker.business.models import EntityType, Layer
from rag.pii_worker.repositories.ner import NerRepository

URL = "http://ner-service:8000/detect"


@respx.mock
def test_detect_sends_texts_and_maps_spans_in_order() -> None:
    route = respx.post(URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {
                        "spans": [
                            {"start": 0, "end": 10, "type": "PER", "score": 0.85},
                            {"start": 20, "end": 27, "type": "ORG", "score": 0.85},
                        ]
                    },
                    {"spans": [{"start": 3, "end": 9, "type": "LOC", "score": 0.85}]},
                ]
            },
        )
    )
    repository = NerRepository("http://ner-service:8000")

    results = asyncio.run(repository.detect(["Anna Meier at Acme AG", "in Zuerich"]))

    assert json.loads(route.calls[0].request.content) == {
        "texts": ["Anna Meier at Acme AG", "in Zuerich"]
    }
    assert [[(span.start, span.end, span.type) for span in group] for group in results] == [
        [
            (0, 10, EntityType.PERSON),
            (20, 27, EntityType.ORGANIZATION),
        ],
        [(3, 9, EntityType.ADDRESS)],
    ]
    assert all(span.layer is Layer.NER for group in results for span in group)


@respx.mock
def test_empty_texts_do_not_call_the_provider() -> None:
    route = respx.post(URL).mock(return_value=httpx.Response(200, json={"results": []}))

    results = asyncio.run(NerRepository("http://ner-service:8000").detect([]))

    assert results == []
    assert not route.called


@respx.mock
def test_a_provider_error_is_transient() -> None:
    respx.post(URL).mock(return_value=httpx.Response(503))

    with pytest.raises(TransientError) as caught:
        asyncio.run(NerRepository("http://ner-service:8000").detect(["Anna Meier"]))

    assert caught.value.code is ErrorCode.DEPENDENCY_UNAVAILABLE


@respx.mock
def test_a_connection_error_is_transient() -> None:
    respx.post(URL).mock(side_effect=httpx.ConnectError("down"))

    with pytest.raises(TransientError) as caught:
        asyncio.run(NerRepository("http://ner-service:8000").detect(["Anna Meier"]))

    assert caught.value.code is ErrorCode.DEPENDENCY_UNAVAILABLE


@respx.mock
def test_a_malformed_span_is_transient() -> None:
    respx.post(URL).mock(
        return_value=httpx.Response(
            200,
            json={"results": [{"spans": [{"start": 5, "end": 1, "type": "PER", "score": 0.85}]}]},
        )
    )

    with pytest.raises(TransientError):
        asyncio.run(NerRepository("http://ner-service:8000").detect(["Anna Meier"]))


@respx.mock
def test_a_missing_result_is_transient() -> None:
    respx.post(URL).mock(return_value=httpx.Response(200, json={"results": []}))

    with pytest.raises(TransientError):
        asyncio.run(NerRepository("http://ner-service:8000").detect(["Anna Meier"]))


@respx.mock
def test_the_ner_client_never_logs_the_text(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    seeded = "Anna Meier born 01.02.1980"
    respx.post(URL).mock(return_value=httpx.Response(200, json={"results": [{"spans": []}]}))

    asyncio.run(NerRepository("http://ner-service:8000").detect([seeded]))

    assert seeded not in caplog.text
    assert "Anna Meier" not in caplog.text


@respx.mock
def test_texts_are_sent_in_bounded_batches() -> None:
    route = respx.post(URL).mock(
        side_effect=[
            httpx.Response(200, json={"results": [{"spans": []}, {"spans": []}]}),
            httpx.Response(200, json={"results": [{"spans": []}]}),
        ]
    )
    repository = NerRepository("http://ner-service:8000", batch_size=2)

    results = asyncio.run(repository.detect(["a", "b", "c"]))

    assert len(route.calls) == 2
    assert json.loads(route.calls[0].request.content) == {"texts": ["a", "b"]}
    assert json.loads(route.calls[1].request.content) == {"texts": ["c"]}
    assert len(results) == 3
