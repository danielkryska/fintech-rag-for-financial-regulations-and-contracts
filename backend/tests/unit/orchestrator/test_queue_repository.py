from __future__ import annotations

import asyncio

import pytest
from orchestrator_fakes import FakeClient, FakeSession, client_error

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import OutgoingMessage
from rag.contracts.dtos import ProcessingJob, ProcessingStep
from rag.orchestrator.repositories.queue import PDF_QUEUE, WorkflowQueueRepository


def _repository(
    client: FakeClient,
    *,
    url: str = "http://sqs/rag-pdf.fifo",
) -> WorkflowQueueRepository:
    return WorkflowQueueRepository(
        FakeSession(client),  # type: ignore[arg-type]
        {PDF_QUEUE: url},
    )


def _message() -> OutgoingMessage:
    job = ProcessingJob(
        docId="doc-1",
        version=1,
        tenant="acme",
        step=ProcessingStep.EXTRACT,
        sourceKey="raw/acme/doc-1/1/policy.pdf",
        attempt=1,
    )
    return OutgoingMessage(
        queue=PDF_QUEUE,
        body=job,
        group_id="doc-1",
        dedup_id="doc-1:v1:EXTRACT",
        attributes={"Authorization": "Bearer svc-token"},
    )


def test_send_sets_group_dedup_and_attributes() -> None:
    client = FakeClient()

    asyncio.run(_repository(client).send(_message()))

    name, kwargs = client.calls[0]
    assert name == "send_message"
    assert kwargs["QueueUrl"] == "http://sqs/rag-pdf.fifo"
    assert kwargs["MessageGroupId"] == "doc-1"
    assert kwargs["MessageDeduplicationId"] == "doc-1:v1:EXTRACT"
    assert kwargs["MessageAttributes"]["Authorization"] == {
        "DataType": "String",
        "StringValue": "Bearer svc-token",
    }
    assert '"step":"EXTRACT"' in kwargs["MessageBody"]


def test_unconfigured_queue_url_is_a_configuration_error() -> None:
    repository = _repository(FakeClient(), url="")

    with pytest.raises(PermanentError) as caught:
        asyncio.run(repository.send(_message()))

    assert caught.value.code == ErrorCode.CONFIGURATION


def test_send_failure_is_transient() -> None:
    client = FakeClient(put_error=client_error("InternalError", 500))

    with pytest.raises(TransientError):
        asyncio.run(_repository(client).send(_message()))
