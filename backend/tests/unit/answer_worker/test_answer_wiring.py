from __future__ import annotations

import asyncio

import pytest
from answer_fakes import FakeLLM, FakeStream, make_claims

from rag.answer_worker import app as app_module
from rag.answer_worker.app import build_application
from rag.answer_worker.business.service import AnswerService
from rag.answer_worker.repositories.llm import OpenAIChatClient
from rag.answer_worker.repositories.verify import NliVerifyRepository
from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.settings import Settings


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "valkey_url": "redis://localhost:6379/0",
        "answer_audience": "rag-answer",
        "audit_bucket": "rag-audit-test",
        "quota_table": "rag-quota-test",
        "llm_model": "local-test-double",
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def test_build_application_wires_the_answer_worker() -> None:
    application = build_application(
        _settings(),
        llm=FakeLLM(),
        stream=FakeStream(),  # type: ignore[arg-type]
    )

    assert isinstance(application.worker, AnswerService)


def test_the_openai_client_is_the_default() -> None:
    application = build_application(_settings(), stream=FakeStream())

    assert isinstance(application.worker._llm, OpenAIChatClient)


def test_the_low_model_and_verifier_are_injected() -> None:
    application = build_application(
        _settings(nli_verify_enabled=True, llm_low_model="low-test-model"),
        stream=FakeStream(),
    )

    assert application.worker._low_model == "low-test-model"
    assert isinstance(application.worker._verifier, NliVerifyRepository)


def test_verification_is_optional() -> None:
    application = build_application(_settings(), stream=FakeStream())

    assert application.worker._verifier is None


def test_the_openai_client_reads_the_key_from_the_secret_provider() -> None:
    application = build_application(
        _settings(llm_secret_arn="arn:aws:secretsmanager:eu-central-1:1:secret:llm"),
        stream=FakeStream(),
    )

    client = application.worker._llm
    assert isinstance(client, OpenAIChatClient)
    assert client._api_key is None
    assert client._api_key_provider is not None


def test_a_missing_llm_base_url_fails_closed() -> None:
    with pytest.raises(PermanentError) as raised:
        build_application(
            _settings(llm_base_url=""),
            stream=FakeStream(),
        )

    assert raised.value.code is ErrorCode.CONFIGURATION


def test_a_missing_valkey_url_fails_closed() -> None:
    with pytest.raises(PermanentError) as raised:
        build_application(_settings(valkey_url=""), llm=FakeLLM(), stream=FakeStream())

    assert raised.value.code is ErrorCode.CONFIGURATION


def test_build_application_binds_the_answer_audience(monkeypatch) -> None:
    calls: list[str] = []

    class RecordingAuth:
        def __init__(self, settings: Settings) -> None:
            self._settings = settings

        async def verify_async(
            self,
            token: str,
            *,
            audience: str,
            require_azp: bool = True,
        ):
            calls.append(audience)
            return make_claims()

    monkeypatch.setattr(app_module, "AuthService", RecordingAuth)
    application = build_application(
        _settings(answer_audience="rag-answer-test"),
        llm=FakeLLM(),
        stream=FakeStream(),  # type: ignore[arg-type]
    )

    asyncio.run(application.worker._verify_token("obo-token"))

    assert calls == ["rag-answer-test"]
