"""Token counting and cost for the retrieval audit."""

from __future__ import annotations

from functools import lru_cache

import tiktoken

_ENCODING_NAME = "cl100k_base"


@lru_cache(maxsize=1)
def _encoder() -> tiktoken.Encoding:
    return tiktoken.get_encoding(_ENCODING_NAME)


def count_tokens(text: str) -> int:
    return len(_encoder().encode(text))


def cost_usd(
    tokens_in: int,
    tokens_out: int,
    *,
    in_per_1k: float,
    out_per_1k: float,
) -> float:
    return (tokens_in / 1000.0) * in_per_1k + (tokens_out / 1000.0) * out_per_1k
