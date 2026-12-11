"""NLI claim verification against the cited passages.

The model is ``cross-encoder/nli-deberta-v3-xsmall`` (ADR-0013) exported to ONNX
and published under ``nli/`` in ``rag-classifier-models``. The artifact is
loaded through the hash-verifying model store. When the model or the inference
toolchain is absent the repository returns ``not_ready``; the answer worker then
holds the answer instead of streaming it unverified.
"""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import AppError
from rag.commons.settings import Settings
from rag.query_prep.repositories.model_store import ModelArtifactRepository

VerifyStatus = Literal["entailed", "not_entailed", "not_ready"]
ClaimRunner = Callable[[Sequence[str], Sequence[str], Mapping[str, bytes]], VerifyStatus]

MAX_PAIR_TOKENS = 512


class VerifyRepository(ABC):
    @abstractmethod
    async def verify(self, claims: Sequence[str], passages: Sequence[str]) -> VerifyStatus: ...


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

    async def verify(self, claims: Sequence[str], passages: Sequence[str]) -> VerifyStatus:
        if not claims or not passages:
            return "not_entailed"
        try:
            artifact = await self._artifacts.load(self._model_name)
        except AppError:
            return "not_ready"
        if self._runner is not None:
            return self._runner(claims, passages, artifact.files)
        return _run_onnx(artifact.files, claims, passages)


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


def _run_onnx(
    files: Mapping[str, bytes],
    claims: Sequence[str],
    passages: Sequence[str],
) -> VerifyStatus:
    try:
        import numpy as np  # noqa: PLC0415 - optional inference toolchain
        import onnxruntime as ort  # noqa: PLC0415 - optional inference toolchain
        from tokenizers import Tokenizer  # noqa: PLC0415 - optional inference toolchain
    except ImportError:  # the worker image has no NLI toolchain yet
        return "not_ready"
    try:
        model = files["model.onnx"]
        tokenizer_file = files["tokenizer.json"]
        config = json.loads(files["config.json"].decode("utf-8"))
        labels = _labels(config)
        tokenizer = Tokenizer.from_str(tokenizer_file.decode("utf-8"))
        tokenizer.enable_truncation(max_length=MAX_PAIR_TOKENS)
        session = ort.InferenceSession(model, providers=["CPUExecutionProvider"])
    except (KeyError, ValueError, TypeError, UnicodeDecodeError):
        return "not_ready"
    input_names = {item.name for item in session.get_inputs()}
    try:
        for claim in claims:
            if not any(
                _pair_entailed(np, session, input_names, tokenizer, labels, passage, claim)
                for passage in passages
            ):
                return "not_entailed"
    except Exception:  # an inference failure must not stream unverified text
        return "not_ready"
    return "entailed"


def _labels(config: Mapping[str, object]) -> dict[int, str]:
    raw = config.get("id2label")
    if not isinstance(raw, Mapping):
        return {}
    return {int(str(key)): str(value).casefold() for key, value in raw.items()}


def _pair_entailed(  # noqa: PLR0913, PLR0917 - one inference call's explicit inputs
    np: Any,
    session: Any,
    input_names: set[str],
    tokenizer: Any,
    labels: Mapping[int, str],
    passage: str,
    claim: str,
) -> bool:
    encoding = tokenizer.encode(passage, claim)
    feeds: dict[str, Any] = {}
    ids = np.array([encoding.ids], dtype=np.int64)
    mask = np.array([encoding.attention_mask], dtype=np.int64)
    if "input_ids" in input_names:
        feeds["input_ids"] = ids
    if "attention_mask" in input_names:
        feeds["attention_mask"] = mask
    if not feeds:
        return False
    logits = session.run(None, feeds)[0]
    scores = np.exp(logits - logits.max(axis=1, keepdims=True))
    scores = scores / scores.sum(axis=1, keepdims=True)
    index = int(scores[0].argmax())
    return labels.get(index) == "entailment"


__all__ = ["NliVerifyRepository", "VerifyRepository", "VerifyStatus", "build_verify_repository"]
