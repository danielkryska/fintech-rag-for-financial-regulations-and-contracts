from __future__ import annotations

from rag.commons.settings import Settings
from rag.indexing_coordinator.app import build_application


def test_build_application_wires_the_indexing_coordinator() -> None:
    settings = Settings(
        processed_bucket="rag-processed-test",
        documents_table="rag-documents-test",
        embedding_queue_url="http://localhost:4566/000000000000/rag-embedding.fifo",
        embedding_model="bge-m3",
        aws_endpoint_url="http://localhost:4566",
    )

    application = build_application(settings)

    assert application.coordinator is not None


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
