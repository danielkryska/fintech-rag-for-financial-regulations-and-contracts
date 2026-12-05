from __future__ import annotations

from rag.commons.settings import Settings
from rag.orchestrator.app import build_application


def test_build_application_wires_without_network_calls() -> None:
    settings = Settings(
        service_name="rag-orchestrator-test",
        documents_table="rag-documents-test",
        temp_meta_table="rag-temp-meta-test",
        raw_docs_bucket="rag-raw-docs-test",
        quarantine_bucket="rag-quarantine-test",
        audit_bucket="rag-audit-test",
        pdf_queue_url="http://localhost:4566/000000000000/rag-pdf.fifo",
        pii_queue_url="http://localhost:4566/000000000000/rag-pii.fifo",
        temp_reg_queue_url="http://localhost:4566/000000000000/rag-temp-reg.fifo",
        aws_endpoint_url="http://localhost:4566",
    )

    application = build_application(settings)

    assert application.orchestrator is not None
