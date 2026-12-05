from __future__ import annotations

from rag.commons.settings import Settings
from rag.temp_reg_worker.app import build_application


def test_build_application_wires_the_temp_registration_worker() -> None:
    settings = Settings(
        documents_table="rag-documents-test",
        temp_chunks_bucket="rag-temp-chunks-test",
        processed_bucket="rag-processed-test",
        audit_bucket="rag-audit-test",
        orchestrator_queue_url="http://localhost:4566/000000000000/rag-orchestrator.fifo",
        aws_endpoint_url="http://localhost:4566",
    )

    application = build_application(settings)

    assert application.worker is not None
