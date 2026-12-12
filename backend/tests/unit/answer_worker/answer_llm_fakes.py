"""Test-only chat client: a deterministic cited answer with the first placeholder."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable

from rag.answer_worker.business.costs import cost_usd, count_tokens
from rag.answer_worker.business.models import ChatUsage
from rag.answer_worker.business.prompt_render import render_user_message
from rag.answer_worker.repositories.llm import ChatClient
from rag.contracts.dtos import AnswerPrompt

TokenSink = Callable[[str], Awaitable[None]]
CancelCheck = Callable[[], Awaitable[bool]]


class DeterministicChatClient(ChatClient):
    def __init__(
        self,
        model_id: str = "local-test-double",
        *,
        chunk_size: int = 12,
        in_per_1k: float = 0.0,
        out_per_1k: float = 0.0,
    ) -> None:
        self._model_id = model_id
        self._chunk_size = max(1, chunk_size)
        self._in_per_1k = in_per_1k
        self._out_per_1k = out_per_1k

    @property
    def model_id(self) -> str:
        return self._model_id

    async def stream(
        self,
        prompt: AnswerPrompt,
        *,
        on_token: TokenSink,
        should_cancel: CancelCheck,
        model: str | None = None,
    ) -> ChatUsage:
        selected = model or self._model_id
        key = prompt.allowedKeys[0] if prompt.allowedKeys else "The supplier"
        text = json.dumps(
            {
                "segments": [f"{key} is not liable for indirect losses [1]."],
                "citations": [1],
            }
        )
        tokens_in = count_tokens(prompt.system) + count_tokens(render_user_message(prompt))
        tokens_out = count_tokens(text)
        for start in range(0, len(text), self._chunk_size):
            if await should_cancel():
                return ChatUsage(tokens_in, tokens_out, selected, 0.0, cancelled=True)
            await on_token(text[start : start + self._chunk_size])
        cost = cost_usd(
            tokens_in,
            tokens_out,
            in_per_1k=self._in_per_1k,
            out_per_1k=self._out_per_1k,
        )
        return ChatUsage(tokens_in, tokens_out, selected, cost)


__all__ = ["DeterministicChatClient"]
