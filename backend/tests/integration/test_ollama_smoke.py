"""Local Ollama smoke test for the OpenAI-standard answer client.

Runs only with the ``integration`` marker and a local Ollama serving the
configured model. It skips cleanly when Ollama is unreachable or the model is
not pulled, so CI (which excludes integration tests) and developer machines
without the model never fail. It asserts the protocol, not answer quality.
"""

from __future__ import annotations

import asyncio
import os

import httpx
import pytest

from rag.answer_worker.repositories.llm import OpenAIChatClient
from rag.contracts.dtos import AnswerPrompt, PromptPassage

pytestmark = pytest.mark.integration

DEFAULT_BASE_URL = "http://localhost:11434/v1"
DEFAULT_MODEL = "llama3.2:3b"
PROBE_TIMEOUT_SECONDS = 3.0
# A cold model load can exceed two minutes on a developer machine.
REQUEST_TIMEOUT_SECONDS = 300.0


def _unavailable_reason(base_url: str, model: str) -> str | None:
    try:
        response = httpx.get(f"{base_url.rstrip('/')}/models", timeout=PROBE_TIMEOUT_SECONDS)
    except httpx.HTTPError as exc:
        return f"ollama not reachable ({type(exc).__name__})"
    if response.status_code != 200:
        return f"ollama returned status {response.status_code}"
    try:
        payload = response.json()
    except ValueError:
        return "ollama returned a non-JSON model list"
    data = payload.get("data") if isinstance(payload, dict) else None
    ids = {
        item.get("id")
        for item in data or []
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    }
    if model not in ids:
        return f"model {model} is not pulled"
    return None


def _prompt() -> AnswerPrompt:
    return AnswerPrompt(
        system="Answer only from the passage and cite it as [1].",
        question="What does the policy say about liability?",
        passages=[
            PromptPassage(
                n=1,
                chunkId="0000000000000001",
                title="Liability",
                pageStart=1,
                pageEnd=1,
                text="The supplier is liable for direct losses.",
            )
        ],
        allowedKeys=[],
    )


def test_the_openai_client_streams_from_local_ollama() -> None:
    base_url = os.environ.get("LLM_BASE_URL", DEFAULT_BASE_URL)
    model = os.environ.get("LLM_MODEL", DEFAULT_MODEL)
    reason = _unavailable_reason(base_url, model)
    if reason is not None:
        pytest.skip(reason)
    client = OpenAIChatClient(
        base_url=base_url,
        api_key=None,
        model=model,
        timeout_seconds=REQUEST_TIMEOUT_SECONDS,
    )

    chunks: list[str] = []

    async def on_token(text: str) -> None:
        chunks.append(text)

    async def should_cancel() -> bool:
        return False

    usage = asyncio.run(client.stream(_prompt(), on_token=on_token, should_cancel=should_cancel))

    assert "".join(chunks).strip()
    assert usage.model == model
    assert usage.tokens_in >= 0
    assert usage.tokens_out >= 0
    assert usage.cancelled is False
