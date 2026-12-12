"""The in-process ONNX risk classifier from the classifier model store.

The active artifact is loaded once per warm worker and its session is reused.
The training label for a low-risk question is 1, so class column 1 is P(low); a
missing artifact, an absent ONNX runtime, or an inference failure raises and the
tier rules fall back to the heuristic classifier with an explicit reason.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from rag.commons.aws import AwsSessionFactory
from rag.commons.model_store import ModelArtifactRepository
from rag.commons.settings import Settings
from rag.query_prep.business.risk_rules import CLASSIFIER_VERSION, Tier

RISK_MODEL_NAME = "risk"
LOW_CLASS_INDEX = 1
LOW_PROBABILITY = 0.5
UNAVAILABLE_VERSION = "risk-unavailable"
FAILURE_RETRY_SECONDS = 60.0


class ClassifierUnavailable(Exception):
    """The artifact or the inference path cannot produce a tier."""


@dataclass(frozen=True, slots=True)
class _Runtime:
    np: Any
    session: Any
    input_name: str


class OnnxRiskClassifier:
    def __init__(
        self,
        artifacts: ModelArtifactRepository,
        *,
        clock: Callable[[], float] = time.monotonic,
        failure_retry_seconds: float = FAILURE_RETRY_SECONDS,
    ) -> None:
        self._artifacts = artifacts
        self._clock = clock
        self._failure_retry_seconds = failure_retry_seconds
        self._runtime: _Runtime | None = None
        self._loaded = False
        self._retry_at = 0.0
        self._version = CLASSIFIER_VERSION
        self._lock = asyncio.Lock()

    @property
    def version(self) -> str:
        return self._version

    async def prepare(self) -> None:
        if self._loaded or self._clock() < self._retry_at:
            return
        async with self._lock:
            if self._loaded or self._clock() < self._retry_at:
                return
            try:
                artifact = await self._artifacts.load(RISK_MODEL_NAME)
                self._runtime = _build_runtime(artifact.files)
            except Exception:  # an unavailable model must not fail the query path
                self._retry_at = self._clock() + self._failure_retry_seconds
                self._version = UNAVAILABLE_VERSION
                return
            self._version = f"risk-v{artifact.version}"
            self._loaded = True

    def __call__(self, question: str) -> tuple[Tier, float]:
        runtime = self._runtime
        if runtime is None:
            raise ClassifierUnavailable("the risk classifier is not loaded")
        try:
            outputs = runtime.session.run(
                None,
                {runtime.input_name: runtime.np.array([[question]], dtype=object)},
            )
            probabilities = outputs[1]
            low = float(probabilities[0][LOW_CLASS_INDEX])
        except Exception as exc:  # an inference failure must never route a query low
            raise ClassifierUnavailable("the risk classifier failed") from exc
        if low >= LOW_PROBABILITY:
            return "low", low
        return "standard", 1.0 - low


def _build_runtime(files: Mapping[str, bytes]) -> _Runtime:
    try:
        import numpy as np  # noqa: PLC0415 - absent from the local musl layer
        import onnxruntime as ort  # noqa: PLC0415 - absent from the local musl layer
    except ImportError as exc:
        raise ClassifierUnavailable("the ONNX runtime is not installed") from exc
    if "model.onnx" not in files:
        raise ValueError("the risk model is missing model.onnx")
    session = ort.InferenceSession(files["model.onnx"], providers=["CPUExecutionProvider"])
    inputs = session.get_inputs()
    if not inputs:
        raise ValueError("the risk model has no inputs")
    return _Runtime(np=np, session=session, input_name=inputs[0].name)


def build_risk_classifier(settings: Settings) -> OnnxRiskClassifier:
    artifacts = ModelArtifactRepository(
        AwsSessionFactory(settings),
        settings.classifier_model_bucket,
        prefix=settings.classifier_model_prefix,
    )
    return OnnxRiskClassifier(artifacts)


__all__ = [
    "ClassifierUnavailable",
    "OnnxRiskClassifier",
    "build_risk_classifier",
]
