from __future__ import annotations

from rag.commons.settings import Settings
from rag.pii_worker.app import build_application


def test_build_application_wires_the_pass_through_worker() -> None:
    settings = Settings(
        temp_chunks_bucket="rag-temp-chunks-test",
        orchestrator_queue_url="http://localhost:4566/000000000000/rag-orchestrator.fifo",
        pii_stage="passthrough",
        aws_endpoint_url="http://localhost:4566",
    )

    application = build_application(settings)

    assert application.worker is not None
