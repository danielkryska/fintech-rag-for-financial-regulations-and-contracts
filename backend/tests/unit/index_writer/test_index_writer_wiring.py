from __future__ import annotations

from rag.commons.settings import Settings
from rag.index_writer.app import build_application


def test_build_application_wires_the_index_writer() -> None:
    settings = Settings(
        app_env="local",
        processed_bucket="rag-processed-test",
        chunks_table="rag-chunks-test",
        documents_table="rag-documents-test",
        opensearch_url="http://localhost:9200",
        index_number_of_replicas=0,
    )

    application = build_application(settings)

    assert application.service is not None


def test_settings_read_the_index_writer_environment() -> None:
    settings = Settings.from_env(
        {
            "CHUNKS_TABLE": "rag-chunks-test",
            "CHUNKS_INDEX_ALIAS": "rag-chunks",
            "CHUNKS_INDEX_WRITE_ALIAS": "rag-chunks-write",
            "CHUNKS_INDEX_VERSION": "3",
            "INDEX_TEMPLATE_PATH": "custom/index_template.json",
            "INDEX_NUMBER_OF_REPLICAS": "1",
            "INDEX_OLD_VERSION_RETENTION_DAYS": "14",
            "OPENSEARCH_TIMEOUT_SECONDS": "999",
        }
    )

    assert settings.chunks_table == "rag-chunks-test"
    assert settings.chunks_index_alias == "rag-chunks"
    assert settings.chunks_index_write_alias == "rag-chunks-write"
    assert settings.chunks_index_version == 3
    assert settings.index_template_path == "custom/index_template.json"
    assert settings.index_number_of_replicas == 1
    assert settings.index_old_version_retention_days == 14
    assert settings.opensearch_timeout_seconds == 120.0
    assert settings.resolved_index_replicas == 1
