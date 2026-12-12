from __future__ import annotations

import asyncio
from typing import Any

from rag.answer_worker.repositories import verify as verify_module
from rag.answer_worker.repositories.verify import NliVerifyRepository, build_verify_repository
from rag.commons.errors import ErrorCode, TransientError
from rag.commons.model_store import ModelArtifact
from rag.commons.settings import Settings


class FakeArtifacts:
    def __init__(
        self,
        files: dict[str, bytes] | None = None,
        *,
        error: Exception | None = None,
    ) -> None:
        self.files = files or {}
        self.error = error
        self.calls: list[str] = []

    async def load(self, name: str) -> ModelArtifact:
        self.calls.append(name)
        if self.error is not None:
            raise self.error
        return ModelArtifact(name=name, version=1, files=self.files)


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "nli_verify_enabled": True,
        "classifier_model_bucket": "rag-classifier-models-test",
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_a_runner_verdict_is_returned_with_the_artifact_files() -> None:
    calls: list[tuple[list[str], list[str], dict[str, bytes]]] = []

    def runner(claims: Any, passages: Any, files: Any) -> str:
        calls.append((list(claims), list(passages), dict(files)))
        return "entailed"

    repository = NliVerifyRepository(
        FakeArtifacts({"model.onnx": b"model"}),  # type: ignore[arg-type]
        runner=runner,
    )

    status = asyncio.run(repository.verify(["claim"], ["passage"]))

    assert status == "entailed"
    assert calls == [(["claim"], ["passage"], {"model.onnx": b"model"})]


def test_a_missing_artifact_is_not_ready() -> None:
    repository = NliVerifyRepository(
        FakeArtifacts(
            error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "store down"),
        ),  # type: ignore[arg-type]
    )

    assert asyncio.run(repository.verify(["claim"], ["passage"])) == "not_ready"


def test_without_the_inference_toolchain_the_result_is_not_ready() -> None:
    repository = NliVerifyRepository(
        FakeArtifacts({"model.onnx": b"model"}),  # type: ignore[arg-type]
    )

    assert asyncio.run(repository.verify(["claim"], ["passage"])) == "not_ready"


def test_empty_claims_or_passages_are_not_entailed() -> None:
    repository = NliVerifyRepository(FakeArtifacts())  # type: ignore[arg-type]

    assert asyncio.run(repository.verify([], ["passage"])) == "not_entailed"
    assert asyncio.run(repository.verify(["claim"], [])) == "not_entailed"


def test_the_verifier_is_optional_and_selectable() -> None:
    assert build_verify_repository(_settings(nli_verify_enabled=False)) is None
    assert isinstance(build_verify_repository(_settings()), NliVerifyRepository)


def test_the_artifact_is_loaded_once_for_repeated_verifications() -> None:
    artifacts = FakeArtifacts({"model.onnx": b"model"})

    def runner(claims: Any, passages: Any, files: Any) -> str:
        return "entailed"

    repository = NliVerifyRepository(artifacts, runner=runner)  # type: ignore[arg-type]

    assert asyncio.run(repository.verify(["claim"], ["passage"])) == "entailed"
    assert asyncio.run(repository.verify(["claim"], ["passage"])) == "entailed"
    assert artifacts.calls == ["nli"]


def test_the_inference_session_is_built_once(monkeypatch) -> None:
    built: list[dict[str, bytes]] = []

    def build(files: dict[str, bytes]):
        built.append(files)
        return object()

    monkeypatch.setattr(verify_module, "_build_runtime", build)
    monkeypatch.setattr(verify_module, "_pair_entailed", lambda runtime, passage, claim: True)
    repository = NliVerifyRepository(
        FakeArtifacts({"model.onnx": b"model"}),  # type: ignore[arg-type]
    )

    assert asyncio.run(repository.verify(["claim"], ["passage"])) == "entailed"
    assert asyncio.run(repository.verify(["claim"], ["passage"])) == "entailed"
    assert len(built) == 1
