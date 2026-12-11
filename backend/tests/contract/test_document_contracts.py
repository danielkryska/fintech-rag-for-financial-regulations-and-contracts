from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ValidationError
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from rag.contracts import dtos
from rag.contracts.codegen import (
    DTO_DIR,
    REPO_ROOT,
    SCHEMA_DIR,
    _allows_null,
    generate,
    load_schemas,
)
from rag.temp_reg_worker.business.manifest import build_manifest
from rag.temp_reg_worker.models import ChunkDocument, DocumentInfo

SCHEMAS = load_schemas()
SCHEMA_REGISTRY = Registry().with_resources(
    (
        str(schema["$id"]),
        Resource.from_contents(schema, default_specification=DRAFT202012),
    )
    for schema in SCHEMAS.values()
)
SCHEMA_KEYS = sorted(SCHEMAS)
OBJECT_SCHEMA_KEYS = [key for key in SCHEMA_KEYS if SCHEMAS[key].get("type") == "object"]
TS_PATH = REPO_ROOT / "ui" / "src" / "api" / "types.ts"

CONTRACT_SCHEMA_KEYS = frozenset(
    {
        "answer-prompt",
        "answer-requested",
        "chat-turn",
        "chunk-passage",
        "context-requested",
        "document-archive-request",
        "document-create-request",
        "document-create-response",
        "document-get",
        "document-list",
        "document-search-query",
        "document-status",
        "document-update-request",
        "embed-job",
        "entitlements",
        "feedback",
        "file-processed-event",
        "file-status",
        "guard-result",
        "index-write-job",
        "manifest",
        "prepared-query-message",
        "processing-job",
        "processing-step",
        "prompt-passage",
        "provisional-tier",
        "query-message",
        "question-accepted",
        "question-request",
        "ranked-passage",
        "retry-request",
        "retry-response",
        "search-filters",
        "search-info",
        "step-done",
        "stream-event",
        "stream-outcome",
        "stream-usage",
    }
)


def _dto_class(schema: dict[str, Any]) -> Any:
    return getattr(dtos, str(schema["title"]))


def test_contract_set_is_complete() -> None:
    assert set(SCHEMA_KEYS) == CONTRACT_SCHEMA_KEYS


def test_generated_typescript_declares_every_contract() -> None:
    typescript = TS_PATH.read_text(encoding="utf-8")

    for schema in SCHEMAS.values():
        title = str(schema["title"])
        assert f"interface {title} " in typescript or f"type {title} =" in typescript


@pytest.mark.parametrize("key", SCHEMA_KEYS)
def test_schema_examples_validate(key: str) -> None:
    schema = SCHEMAS[key]
    examples = schema.get("examples", [])
    assert examples, f"{key} has no examples"
    validator = Draft202012Validator(schema, registry=SCHEMA_REGISTRY)
    for example in examples:
        errors = sorted(validator.iter_errors(example), key=str)
        assert not errors, [error.message for error in errors]


@pytest.mark.parametrize("key", SCHEMA_KEYS)
def test_dto_parses_schema_examples(key: str) -> None:
    schema = SCHEMAS[key]
    dto_class = _dto_class(schema)
    for example in schema.get("examples", []):
        if issubclass(dto_class, BaseModel):
            parsed = dto_class.model_validate(example)
            assert parsed.model_dump(mode="json") == example
        else:
            assert dto_class(example).value == example


@pytest.mark.parametrize("key", OBJECT_SCHEMA_KEYS)
def test_dto_fields_match_schema(key: str) -> None:
    schema = SCHEMAS[key]
    dto_class = _dto_class(schema)
    assert set(dto_class.model_fields) == set(schema["properties"])
    required = {name for name, field in dto_class.model_fields.items() if field.is_required()}
    assert required == set(schema.get("required", []))


def _optional_non_null(key: str) -> list[str]:
    schema = SCHEMAS[key]
    required = set(schema.get("required", []))
    return [
        name
        for name, prop in schema["properties"].items()
        if name not in required and not _allows_null(prop) and "default" not in prop
    ]


OPTIONAL_NON_NULL = [(key, name) for key in OBJECT_SCHEMA_KEYS for name in _optional_non_null(key)]


@pytest.mark.parametrize(("key", "name"), OPTIONAL_NON_NULL)
def test_optional_non_null_field_rejects_an_explicit_null(key: str, name: str) -> None:
    schema = SCHEMAS[key]
    example = dict(schema["examples"][0])
    example[name] = None

    with pytest.raises(ValidationError):
        _dto_class(schema).model_validate(example)


@pytest.mark.parametrize(("key", "name"), OPTIONAL_NON_NULL)
def test_optional_non_null_field_allows_absence(key: str, name: str) -> None:
    schema = SCHEMAS[key]
    example = dict(schema["examples"][0])
    del example[name]

    parsed = _dto_class(schema).model_validate(example)

    assert getattr(parsed, name) is None


def test_nullable_optional_field_still_accepts_an_explicit_null() -> None:
    example = dict(SCHEMAS["document-get"]["examples"][0])
    example["reasonCode"] = None

    parsed = dtos.DocumentGet.model_validate(example)

    assert parsed.reasonCode is None


@pytest.mark.parametrize("key", OBJECT_SCHEMA_KEYS)
def test_dto_rejects_unknown_fields(key: str) -> None:
    schema = SCHEMAS[key]
    dto_class = _dto_class(schema)
    example = dict(schema["examples"][0])
    example["unexpectedField"] = True
    with pytest.raises(ValidationError):
        dto_class.model_validate(example)


def test_update_request_requires_at_least_one_field() -> None:
    with pytest.raises(ValidationError):
        dtos.DocumentUpdateRequest.model_validate({})


def test_document_get_carries_the_archive_flag() -> None:
    example = dict(SCHEMAS["document-get"]["examples"][0])
    example["archived"] = True

    parsed = dtos.DocumentGet.model_validate(example)

    assert parsed.archived is True
    assert "archived" in dtos.DocumentGet.model_fields
    assert "archived" in SCHEMAS["document-get"]["properties"]
    assert "archived" in SCHEMAS["document-get"]["required"]


def test_document_get_rejects_a_missing_archive_flag() -> None:
    example = dict(SCHEMAS["document-get"]["examples"][0])
    del example["archived"]

    with pytest.raises(ValidationError):
        dtos.DocumentGet.model_validate(example)


def test_processing_step_contract_lists_the_pipeline_order() -> None:
    assert [step.value for step in dtos.ProcessingStep] == [
        "REGISTER",
        "EXTRACT",
        "REDACT",
        "PROMOTE",
    ]


def test_file_status_contract_covers_the_processing_lifecycle() -> None:
    assert {status.value for status in dtos.FileStatus} == {
        "UPLOADING",
        "REGISTERED",
        "EXTRACTING",
        "REDACTING",
        "PROCESSED",
        "INDEXING",
        "INDEXED",
        "QUARANTINED",
    }


def test_document_get_carries_processing_progress() -> None:
    properties = SCHEMAS["document-get"]["properties"]

    assert "attempts" in properties
    assert "startedAt" in properties
    assert "attempts" in dtos.DocumentGet.model_fields
    assert "startedAt" in dtos.DocumentGet.model_fields

    example = dict(SCHEMAS["document-get"]["examples"][0])
    example["currentStep"] = "EXTRACT"
    example["attempts"] = 2
    example["startedAt"] = "2026-12-02T10:00:00Z"
    parsed = dtos.DocumentGet.model_validate(example)

    assert parsed.currentStep is dtos.ProcessingStep.EXTRACT
    assert parsed.attempts == 2
    assert parsed.startedAt == "2026-12-02T10:00:00Z"


def test_file_processed_event_points_at_the_manifest() -> None:
    example = SCHEMAS["file-processed-event"]["examples"][0]

    parsed = dtos.FileProcessedEvent.model_validate(example)

    assert parsed.manifestKey.endswith("manifest.json")
    assert parsed.chunkCount == example["chunkCount"]


def test_retry_request_carries_no_fields() -> None:
    assert set(dtos.RetryRequest.model_fields) == set()
    assert dtos.RetryRequest.model_validate({}).model_dump() == {}
    assert "export type RetryRequest = Record<string, never>;" in TS_PATH.read_text(
        encoding="utf-8"
    )


def test_retry_response_reports_the_new_status() -> None:
    example = SCHEMAS["retry-response"]["examples"][0]

    parsed = dtos.RetryResponse.model_validate(example)

    assert parsed.status is dtos.FileStatus.EXTRACTING
    assert parsed.currentStep is dtos.ProcessingStep.EXTRACT
    assert parsed.attempts == example["attempts"]


def test_step_done_carries_a_step_outcome_and_reason() -> None:
    succeeded = SCHEMAS["step-done"]["examples"][0]
    failed = SCHEMAS["step-done"]["examples"][1]

    success = dtos.StepDone.model_validate(succeeded)
    failure = dtos.StepDone.model_validate(failed)

    assert success.step is dtos.ProcessingStep.EXTRACT
    assert success.outcome == "succeeded"
    assert success.reasonCode is None
    assert failure.outcome == "failed"
    assert failure.reasonCode == "PDF_ENCRYPTED"


def test_processing_job_points_at_the_source_artifact() -> None:
    example = SCHEMAS["processing-job"]["examples"][0]

    job = dtos.ProcessingJob.model_validate(example)

    assert job.step is dtos.ProcessingStep.EXTRACT
    assert job.sourceKey.startswith("raw/")
    assert job.tenant == "acme"
    assert job.attempt == example["attempt"]


def test_processing_job_carries_the_attempt() -> None:
    schema = SCHEMAS["processing-job"]

    assert "attempt" in schema["properties"]
    assert "attempt" in schema["required"]
    assert "attempt" in dtos.ProcessingJob.model_fields

    example = dict(schema["examples"][0])
    example["attempt"] = 3

    assert dtos.ProcessingJob.model_validate(example).attempt == 3


def test_generated_artifacts_are_current(tmp_path: Path) -> None:
    generated_dto_dir = tmp_path / "dtos"
    generated_ts_path = tmp_path / "types.ts"
    generate(SCHEMA_DIR, generated_dto_dir, generated_ts_path)

    committed_dtos = {path.name: path.read_text(encoding="utf-8") for path in DTO_DIR.glob("*.py")}
    rendered_dtos = {
        path.name: path.read_text(encoding="utf-8") for path in generated_dto_dir.glob("*.py")
    }
    assert rendered_dtos == committed_dtos
    assert generated_ts_path.read_text(encoding="utf-8") == TS_PATH.read_text(encoding="utf-8")


def _chunk_ids(count: int) -> list[str]:
    return [f"{index:016x}" for index in range(1, count + 1)]


def test_embed_job_batches_at_most_sixty_four_chunk_ids() -> None:
    schema = SCHEMAS["embed-job"]

    assert schema["properties"]["chunkIds"]["maxItems"] == 64

    example = dict(schema["examples"][0])
    example["chunkIds"] = _chunk_ids(65)
    with pytest.raises(ValidationError):
        dtos.EmbedJob.model_validate(example)

    accepted = dict(schema["examples"][0])
    accepted["chunkIds"] = _chunk_ids(64)
    assert len(dtos.EmbedJob.model_validate(accepted).chunkIds) == 64


def test_embed_job_carries_chunk_ids_and_no_vectors() -> None:
    assert set(dtos.EmbedJob.model_fields) == {
        "docId",
        "version",
        "tenant",
        "embeddingModel",
        "chunksKey",
        "chunkIds",
        "batchIndex",
        "batchCount",
    }
    assert "embedding" not in dtos.EmbedJob.model_fields
    assert "vectors" not in dtos.EmbedJob.model_fields


def test_index_write_job_carries_chunk_ids_and_no_vectors() -> None:
    assert set(dtos.IndexWriteJob.model_fields) == {
        "docId",
        "version",
        "tenant",
        "embeddingModel",
        "chunksKey",
        "manifestKey",
        "chunkIds",
        "batchIndex",
        "batchCount",
    }
    assert "embedding" not in dtos.IndexWriteJob.model_fields
    assert "vectors" not in dtos.IndexWriteJob.model_fields


def test_index_write_job_marks_the_last_batch() -> None:
    example = SCHEMAS["index-write-job"]["examples"][0]

    job = dtos.IndexWriteJob.model_validate(example)

    assert job.batchCount == 3
    assert job.batchIndex == job.batchCount


def test_manifest_contract_matches_the_promotion_builder() -> None:
    document = DocumentInfo(
        doc_id="0192f3a4-5b6c-7d8e-9f00-112233445566",
        version=1,
        tenant="acme",
        acl_groups=("/acme/geneva", "/acme/risk"),
        doc_class="regulated",
        status=dtos.DocumentStatus.PROCESSED,
        archived=False,
    )
    chunks = ChunkDocument.model_validate(
        {
            "docId": document.doc_id,
            "version": document.version,
            "tenant": document.tenant,
            "chunkCount": 2,
            "chunks": [
                {"id": "0000000000000001", "isParent": False, "text": "First child text."},
                {"id": "0000000000000002", "isParent": False, "text": "Second child text."},
            ],
        }
    )

    manifest = build_manifest(document, chunks)

    assert dtos.Manifest.model_validate(manifest).model_dump(mode="json") == manifest
