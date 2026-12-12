from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

from rag.commons.errors import ErrorCode, TransientError
from rag.commons.model_store import ModelArtifact
from rag.query_prep.business.risk_rules import (
    LOOKUP_INTENT,
    MODEL_UNAVAILABLE,
    decide_tier,
)
from rag.query_prep.repositories.risk_model import (
    ClassifierUnavailable,
    OnnxRiskClassifier,
)

FIXTURE = (
    Path(__file__).resolve().parents[2] / "fixtures" / "classifier_models" / "risk" / "model.onnx"
)


class FakeArtifacts:
    def __init__(
        self,
        files: dict[str, bytes] | None = None,
        *,
        error: Exception | None = None,
        version: int = 1,
    ) -> None:
        self.files = files or {}
        self.error = error
        self.version = version
        self.calls: list[str] = []

    async def load(self, name: str) -> ModelArtifact:
        self.calls.append(name)
        if self.error is not None:
            raise self.error
        return ModelArtifact(name=name, version=self.version, files=self.files)


def _classifier(artifacts: FakeArtifacts, **overrides: Any) -> OnnxRiskClassifier:
    return OnnxRiskClassifier(artifacts, **overrides)  # type: ignore[arg-type]


def test_the_onnx_classifier_loads_the_artifact_and_scores_a_lookup_low() -> None:
    artifacts = FakeArtifacts({"model.onnx": FIXTURE.read_bytes()}, version=4)
    classifier = _classifier(artifacts)

    asyncio.run(classifier.prepare())
    tier, confidence = classifier("What is the deadline for KYC documents?")

    assert tier == "low"
    assert confidence >= 0.6
    assert classifier.version == "risk-v4"
    assert artifacts.calls == ["risk"]


def test_the_artifact_is_loaded_once_across_messages() -> None:
    artifacts = FakeArtifacts({"model.onnx": FIXTURE.read_bytes()})
    classifier = _classifier(artifacts)

    asyncio.run(classifier.prepare())
    asyncio.run(classifier.prepare())

    assert artifacts.calls == ["risk"]


def test_a_missing_artifact_marks_the_model_unavailable() -> None:
    classifier = _classifier(
        FakeArtifacts(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "store down"))
    )

    asyncio.run(classifier.prepare())

    assert classifier.version == "risk-unavailable"
    with pytest.raises(ClassifierUnavailable):
        classifier("What is the deadline?")


def test_the_rules_fall_back_to_the_heuristic_tier_when_the_model_is_unavailable() -> None:
    classifier = _classifier(
        FakeArtifacts(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "store down"))
    )
    asyncio.run(classifier.prepare())

    decision = decide_tier(
        question="What is the deadline?",
        entity_count=0,
        guard_label="clean",
        follow_up=False,
        classifier=classifier,
    )

    assert decision.tier == "low"
    assert decision.reasons == (MODEL_UNAVAILABLE, LOOKUP_INTENT)


def test_an_absent_onnx_runtime_degrades_without_an_import_crash(monkeypatch) -> None:
    monkeypatch.setitem(sys.modules, "onnxruntime", None)
    classifier = _classifier(FakeArtifacts({"model.onnx": b"not-needed"}))

    asyncio.run(classifier.prepare())
    decision = decide_tier(
        question="What is the deadline?",
        entity_count=0,
        guard_label="clean",
        follow_up=False,
        classifier=classifier,
    )

    assert classifier.version == "risk-unavailable"
    assert decision.tier == "low"
    assert decision.reasons == (MODEL_UNAVAILABLE, LOOKUP_INTENT)


def test_a_malformed_artifact_does_not_route_a_query_low() -> None:
    classifier = _classifier(FakeArtifacts({"model.onnx": b"not-a-model"}))

    asyncio.run(classifier.prepare())

    assert classifier.version == "risk-unavailable"
    with pytest.raises(ClassifierUnavailable):
        classifier("What is the deadline?")
