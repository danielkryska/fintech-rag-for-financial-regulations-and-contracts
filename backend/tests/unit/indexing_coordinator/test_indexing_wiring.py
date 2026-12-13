from __future__ import annotations

from rag.commons.settings import Settings


def test_settings_read_the_embedding_environment() -> None:
    settings = Settings.from_env(
        {
            "EMBEDDING_QUEUE_URL": "http://localhost:4566/000000000000/rag-embedding.fifo",
            "EMBEDDING_MODEL": "bge-m3",
        }
    )

    assert settings.embedding_queue_url.endswith("rag-embedding.fifo")
    assert settings.embedding_model == "bge-m3"


def test_the_embedding_model_defaults_by_profile() -> None:
    assert Settings.from_env({}).embedding_model == "bge-m3"
    assert Settings.from_env({"ENV": "prod"}).embedding_model == "amazon.titan-embed-text-v2:0"
