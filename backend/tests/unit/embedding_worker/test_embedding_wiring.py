from __future__ import annotations

from pydantic import SecretStr

from rag.commons.settings import Settings


def test_settings_read_the_embedding_worker_environment() -> None:
    settings = Settings.from_env(
        {
            "CHUNKS_TABLE": "rag-chunks-test",
            "INDEX_WRITER_QUEUE_URL": ("http://localhost:4566/000000000000/rag-index-writer.fifo"),
            "EMBEDDING_BASE_URL": "http://localhost:11434/v1",
            "EMBEDDING_API_KEY": "local-key",
            "EMBEDDING_TIMEOUT_SECONDS": "999",
            "EMBEDDING_COST_PER_1K_TOKENS": "0.02",
        }
    )

    assert settings.chunks_table == "rag-chunks-test"
    assert settings.index_writer_queue_url.endswith("rag-index-writer.fifo")
    assert settings.embedding_base_url == "http://localhost:11434/v1"
    assert settings.embedding_api_key == SecretStr("local-key")
    assert settings.embedding_timeout_seconds == 120.0
    assert settings.embedding_cost_per_1k_tokens == 0.02


def test_the_embedding_endpoint_falls_back_only_to_the_llm_base_url() -> None:
    settings = Settings.from_env(
        {
            "LLM_BASE_URL": "http://localhost:11434/v1",
            "LLM_API_KEY": "ignored-key",
        }
    )

    assert settings.embedding_base_url == "http://localhost:11434/v1"
    assert settings.embedding_api_key is None
