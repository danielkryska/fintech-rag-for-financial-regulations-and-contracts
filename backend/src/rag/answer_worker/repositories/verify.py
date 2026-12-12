"""NLI claim verification against the cited passages.

The model is ``cross-encoder/nli-deberta-v3-xsmall`` (ADR-0013) exported to ONNX
and published under ``nli/`` in ``rag-classifier-models``. The artifact and its
inference session are loaded once per warm worker. When the model or the
inference toolchain is absent the repository returns ``not_ready``; the answer
worker then holds the answer instead of streaming it unverified.
"""

from __future__ import annotations

import asyncio
import json
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import AppError
from rag.commons.model_store import ModelArtifact, ModelArtifactRepository
from rag.commons.settings import Settings

VerifyStatus = Literal["entailed", "not_entailed", "not_ready"]
ClaimRunner = Callable[[Sequence[str], Sequence[str], Mapping[str, bytes]], VerifyStatus]

MAX_PAIR_TOKENS = 512


class VerifyRepository(ABC):
    @abstractmethod
    async def verify(self, claims: Sequence[str], passages: Sequence[str]) -> VerifyStatus: ...


@dataclass(frozen=True, slots=True)
class _Runtime:
    np: Any
    session: Any
    input_names: frozenset[str]
    tokenizer: Any
    labels: Mapping[int, str]


class NliVerifyRepository(VerifyRepository):
    def __init__(
        self,
        artifacts: ModelArtifactRepository,
        *,
        model_name: str = "nli",
        runner: ClaimRunner | None = None,
    ) -> None:
        self._artifacts = artifacts
        self._model_name = model_name
        self._runner = runner
        self._artifact: ModelArtifact | None = None
        self._runtime: _Runtime | None = None
        self._runtime_built = False
        self._lock = asyncio.Lock()

    async def verify(  # noqa: PLR0911 - one early return per verdict
        self,
        claims: Sequence[str],
        passages: Sequence[str],
    ) -> VerifyStatus:
        if not claims or not passages:
            return "not_entailed"
        artifact = await self._load_artifact()
        if artifact is None:
            return "not_ready"
        if self._runner is not None:
            return self._runner(claims, passages, artifact.files)
        runtime = await self._get_runtime(artifact)
        if runtime is None:
            return "not_ready"
        try:
            for claim in claims:
                if not any(_pair_entailed(runtime, passage, claim) for passage in passages):
                    return "not_entailed"
        except Exception:  # an inference failure must not stream unverified text
            return "not_ready"
        return "entailed"

    async def _load_artifact(self) -> ModelArtifact | None:
        if self._artifact is not None:
            return self._artifact
        async with self._lock:
            if self._artifact is not None:
                return self._artifact
            try:
                self._artifact = await self._artifacts.load(self._model_name)
            except AppError:
                return None
            return self._artifact

    async def _get_runtime(self, artifact: ModelArtifact) -> _Runtime | None:
        if self._runtime_built:
            return self._runtime
        async with self._lock:
            if self._runtime_built:
                return self._runtime
            self._runtime = _build_runtime(artifact.files)
            self._runtime_built = True
            return self._runtime


def build_verify_repository(
    settings: Settings,
    *,
    runner: ClaimRunner | None = None,
) -> VerifyRepository | None:
    if not settings.nli_verify_enabled:
        return None
    artifacts = ModelArtifactRepository(
        AwsSessionFactory(settings),
        settings.classifier_model_bucket,
        prefix=settings.classifier_model_prefix,
    )
    return NliVerifyRepository(artifacts, runner=runner)


def _build_runtime(files: Mapping[str, bytes]) -> _Runtime | None:
    try:
        import numpy as np  # noqa: PLC0415 - optional inference toolchain
        import onnxruntime as ort  # noqa: PLC0415 - optional inference toolchain
        from tokenizers import Tokenizer  # noqa: PLC0415 - optional inference toolchain
    except ImportError:  # the worker image has no NLI toolchain yet
        return None
    try:
        model = files["model.onnx"]
        tokenizer_file = files["tokenizer.json"]
        config = json.loads(files["config.json"].decode("utf-8"))
        tokenizer = Tokenizer.from_str(tokenizer_file.decode("utf-8"))
        tokenizer.enable_truncation(max_length=MAX_PAIR_TOKENS)
        session = ort.InferenceSession(model, providers=["CPUExecutionProvider"])
    except Exception:  # a malformed or missing artifact must not stream unverified text
        return None
    return _Runtime(
        np=np,
        session=session,
        input_names=frozenset(item.name for item in session.get_inputs()),
        tokenizer=tokenizer,
        labels=_labels(config),
    )


def _labels(config: Mapping[str, object]) -> dict[int, str]:
    raw = config.get("id2label")
    if not isinstance(raw, Mapping):
        return {}
    return {int(str(key)): str(value).casefold() for key, value in raw.items()}


def _pair_entailed(runtime: _Runtime, passage: str, claim: str) -> bool:
    encoding = runtime.tokenizer.encode(passage, claim)
    feeds: dict[str, Any] = {}
    ids = runtime.np.array([encoding.ids], dtype=runtime.np.int64)
    mask = runtime.np.array([encoding.attention_mask], dtype=runtime.np.int64)
    if "input_ids" in runtime.input_names:
        feeds["input_ids"] = ids
    if "attention_mask" in runtime.input_names:
        feeds["attention_mask"] = mask
    if not feeds:
        return False
    logits = runtime.session.run(None, feeds)[0]
    scores = runtime.np.exp(logits - logits.max(axis=1, keepdims=True))
    scores = scores / scores.sum(axis=1, keepdims=True)
    index = int(scores[0].argmax())
    return runtime.labels.get(index) == "entailment"


__all__ = ["NliVerifyRepository", "VerifyRepository", "VerifyStatus", "build_verify_repository"]
