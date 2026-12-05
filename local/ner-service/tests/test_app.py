from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient

from app import NER_SCORE, Span, create_app, entity_spans


class FakeDetector:
    def __init__(self, spans: list[list[Span]] | None = None) -> None:
        self.spans = spans
        self.texts: list[str] = []

    def detect(self, texts: Sequence[str]) -> list[list[Span]]:
        self.texts = list(texts)
        if self.spans is not None:
            return self.spans
        return [[Span(start=0, end=len(text), type="PER", score=NER_SCORE)] for text in texts]


def client_with(detector: FakeDetector | None = None) -> TestClient:
    return TestClient(create_app(detector=detector or FakeDetector()))


def test_health_reports_ready() -> None:
    with client_with() as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_reports_not_ready() -> None:
    application = create_app(detector=FakeDetector())
    with TestClient(application) as client:
        application.state.detector = None
        response = client.get("/health")

    assert response.status_code == 503


def test_detect_returns_spans_per_text_in_request_order() -> None:
    detector = FakeDetector(
        [
            [Span(start=0, end=10, type="PER", score=NER_SCORE)],
            [Span(start=0, end=9, type="ORG", score=NER_SCORE)],
            [Span(start=5, end=9, type="LOC", score=NER_SCORE)],
        ]
    )
    with client_with(detector) as client:
        response = client.post("/detect", json={"texts": ["Anna Meier", "Acme AG", "Zug and more"]})

    assert detector.texts == ["Anna Meier", "Acme AG", "Zug and more"]
    assert response.status_code == 200
    assert response.json() == {
        "results": [
            {"spans": [{"start": 0, "end": 10, "type": "PER", "score": NER_SCORE}]},
            {"spans": [{"start": 0, "end": 9, "type": "ORG", "score": NER_SCORE}]},
            {"spans": [{"start": 5, "end": 9, "type": "LOC", "score": NER_SCORE}]},
        ]
    }


def test_detect_rejects_empty_texts() -> None:
    with client_with() as client:
        response = client.post("/detect", json={"texts": []})

    assert response.status_code == 422


def test_validation_error_does_not_echo_request_body() -> None:
    with client_with() as client:
        response = client.post("/detect", json={"texts": ["Anna Meier"], "tenant": "acme"})

    assert response.status_code == 422
    assert "Anna Meier" not in response.text
    assert "acme" not in response.text


def test_request_body_is_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    seeded = "Anna Meier, born 01.02.1980, IBAN CH93 0076 2011 6238 5295 7"
    with client_with() as client:
        response = client.post("/detect", json={"texts": [seeded]})

    assert response.status_code == 200
    assert seeded not in caplog.text
    assert "Anna Meier" not in caplog.text
    assert "CH93" not in caplog.text


@dataclass
class FakeEntity:
    start_char: int
    end_char: int
    label_: str


def test_entity_spans_keeps_only_per_org_loc() -> None:
    entities = [
        FakeEntity(0, 10, "PER"),
        FakeEntity(15, 22, "ORG"),
        FakeEntity(30, 33, "LOC"),
        FakeEntity(40, 48, "MISC"),
    ]

    spans = entity_spans(entities)

    assert [span.model_dump() for span in spans] == [
        {"start": 0, "end": 10, "type": "PER", "score": NER_SCORE},
        {"start": 15, "end": 22, "type": "ORG", "score": NER_SCORE},
        {"start": 30, "end": 33, "type": "LOC", "score": NER_SCORE},
    ]
