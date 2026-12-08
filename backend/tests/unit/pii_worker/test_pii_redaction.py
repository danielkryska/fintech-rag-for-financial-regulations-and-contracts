from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import pytest
from pii_fakes import (
    FakeArtifactStore,
    FakeAuditRepository,
    FakeEntityRegistry,
    FakeNerRepository,
    FakeQueue,
    job_body,
    message,
    pii_chunk_artifact,
)

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.contracts.dtos import ProcessingStep, StepDone
from rag.pii_worker.business.models import DetectedSpan, EntityType, Layer
from rag.pii_worker.business.redaction import PiiRedactionWorker
from rag.pii_worker.repositories.queue import ORCHESTRATOR_QUEUE
from rag.pii_worker.repositories.registry import NewEntity, RegistryEntity
from rag.pii_worker.uow import PiiWorkerUnitOfWork

SOURCE_KEY = "extract/doc-1/1/chunks.json"
OUTPUT_KEY = "pii/doc-1/1/chunks.json"


def _worker(
    store: FakeArtifactStore,
    ner: FakeNerRepository,
    registry: FakeEntityRegistry,
    queue: FakeQueue,
    audit: FakeAuditRepository | None = None,
) -> PiiRedactionWorker:
    audit_repository = audit or FakeAuditRepository()
    return PiiRedactionWorker(
        store,
        ner,
        registry,
        lambda: PiiWorkerUnitOfWork(store, queue, audit_repository),
    )


def _ner_span(start: int, end: int, entity_type: EntityType) -> DetectedSpan:
    return DetectedSpan(start=start, end=end, type=entity_type, score=0.85, layer=Layer.NER)


def _step_done(queue: FakeQueue) -> StepDone:
    assert len(queue.messages) == 1
    body = queue.messages[0].body
    assert isinstance(body, StepDone)
    return body


def _output_text(store: FakeArtifactStore, key: str = OUTPUT_KEY) -> str:
    payload = json.loads(store.puts[key])
    return payload["chunks"][0]["text"]


def test_redaction_replaces_rules_and_names_and_reports_success() -> None:
    text = "Anna Meier paid CH93 0076 2011 6238 5295 7 on 01.02.1980 (date of birth)."
    source = pii_chunk_artifact([text])
    store = FakeArtifactStore({SOURCE_KEY: source})
    queue = FakeQueue()
    ner = FakeNerRepository([[_ner_span(0, 10, EntityType.PERSON)]])
    registry = FakeEntityRegistry(created_placeholders=["Person_1", "Iban_1", "BirthDate_1"])
    worker = _worker(store, ner, registry, queue)

    asyncio.run(worker.handle_message(message(job_body())))

    assert store.gets == [SOURCE_KEY]
    assert _output_text(store) == "<Person_1> paid <Iban_1> on <BirthDate_1> (date of birth)."
    assert registry.create_tenants == ["acme"]
    assert [entity.type for entity in registry.created] == [
        EntityType.PERSON,
        EntityType.IBAN,
        EntityType.BIRTH_DATE,
    ]
    outgoing = queue.messages[0]
    assert outgoing.queue == ORCHESTRATOR_QUEUE
    assert outgoing.group_id == "doc-1"
    assert outgoing.dedup_id == "doc-1:v1:REDACT:attempt:1"
    assert outgoing.attributes["Authorization"] == "Bearer ingest-token"
    done = _step_done(queue)
    assert done.step is ProcessingStep.REDACT
    assert done.outcome == "succeeded"
    assert done.reasonCode is None
    assert done.outputKey == OUTPUT_KEY


def test_only_the_chunk_text_changes() -> None:
    text = "Anna Meier paid CH93 0076 2011 6238 5295 7."
    source = pii_chunk_artifact([text])
    store = FakeArtifactStore({SOURCE_KEY: source})
    ner = FakeNerRepository([[_ner_span(0, 10, EntityType.PERSON)]])
    registry = FakeEntityRegistry(created_placeholders=["Person_1", "Iban_1"])

    asyncio.run(_worker(store, ner, registry, FakeQueue()).handle_message(message(job_body())))

    original = json.loads(source)
    redacted = json.loads(store.puts[OUTPUT_KEY])
    assert {key: redacted[key] for key in redacted if key != "chunks"} == {
        key: original[key] for key in original if key != "chunks"
    }
    original_chunk = original["chunks"][0]
    redacted_chunk = redacted["chunks"][0]
    assert redacted_chunk.pop("entityIds") == ["entity-0", "entity-1"]
    assert redacted_chunk.pop("text") != original_chunk["text"]
    assert redacted_chunk == {key: value for key, value in original_chunk.items() if key != "text"}


def test_worker_output_bytes_are_identical_for_the_same_input() -> None:
    text = "Anna Meier paid CH93 0076 2011 6238 5295 7."
    source = pii_chunk_artifact([text])

    outputs: list[bytes] = []
    for _ in range(2):
        store = FakeArtifactStore({SOURCE_KEY: source})
        ner = FakeNerRepository([[_ner_span(0, 10, EntityType.PERSON)]])
        registry = FakeEntityRegistry(created_placeholders=["Person_1", "Iban_1"])
        asyncio.run(_worker(store, ner, registry, FakeQueue()).handle_message(message(job_body())))
        outputs.append(store.puts[OUTPUT_KEY])

    assert outputs[0] == outputs[1]
    assert b"<Person_1>" in outputs[0]
    assert b"<Iban_1>" in outputs[0]
    assert b"Anna Meier" not in outputs[0]
    assert b"CH93" not in outputs[0]


def test_an_existing_output_makes_a_redelivery_a_no_op_with_a_derived_audit() -> None:
    store = FakeArtifactStore(
        {
            SOURCE_KEY: pii_chunk_artifact(["Anna Meier"]),
            OUTPUT_KEY: pii_chunk_artifact(["<Person_1> and <Review_1>"]),
        }
    )
    ner = FakeNerRepository()
    registry = FakeEntityRegistry()
    queue = FakeQueue()
    audit = FakeAuditRepository()

    asyncio.run(_worker(store, ner, registry, queue, audit).handle_message(message(job_body())))

    assert store.gets == [OUTPUT_KEY]
    assert store.puts == {}
    assert ner.texts == []
    assert registry.lookups == []
    assert audit.entries[0].counts == {"Person": 1, "inReview": 1, "chunks": 1}
    assert _step_done(queue).outcome == "succeeded"


def test_redaction_writes_a_counts_only_audit_entry() -> None:
    text = "Anna Meier paid CH93 0076 2011 6238 5295 7 on 01.02.1980 (date of birth)."
    store = FakeArtifactStore({SOURCE_KEY: pii_chunk_artifact([text])})
    ner = FakeNerRepository([[_ner_span(0, 10, EntityType.PERSON)]])
    registry = FakeEntityRegistry(created_placeholders=["Person_1", "Iban_1", "BirthDate_1"])
    audit = FakeAuditRepository()

    asyncio.run(
        _worker(store, ner, registry, FakeQueue(), audit).handle_message(message(job_body()))
    )

    assert len(audit.entries) == 1
    entry = audit.entries[0]
    assert entry.stage == "redaction"
    assert entry.doc_id == "doc-1"
    assert entry.doc_version == 1
    assert entry.counts == {"Person": 1, "Iban": 1, "BirthDate": 1, "inReview": 0, "chunks": 1}
    serialized = entry.model_dump_json(by_alias=True)
    assert "Anna Meier" not in serialized
    assert "CH93" not in serialized
    assert "01.02.1980" not in serialized


def test_an_audit_failure_is_transient_and_sends_no_message() -> None:
    store = FakeArtifactStore({SOURCE_KEY: pii_chunk_artifact(["Anna Meier"])})
    ner = FakeNerRepository([[_ner_span(0, 10, EntityType.PERSON)]])
    audit = FakeAuditRepository(
        write_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "audit down")
    )
    queue = FakeQueue()

    with pytest.raises(TransientError):
        asyncio.run(
            _worker(store, ner, FakeEntityRegistry(), queue, audit).handle_message(
                message(job_body())
            )
        )

    assert OUTPUT_KEY in store.puts
    assert queue.messages == []


def test_a_missing_source_reports_object_missing() -> None:
    store = FakeArtifactStore()
    queue = FakeQueue()

    asyncio.run(
        _worker(store, FakeNerRepository(), FakeEntityRegistry(), queue).handle_message(
            message(job_body())
        )
    )

    assert store.puts == {}
    assert _step_done(queue).reasonCode == "OBJECT_MISSING"


def test_an_invalid_chunk_file_reports_chunks_invalid() -> None:
    store = FakeArtifactStore({SOURCE_KEY: b"not json"})
    queue = FakeQueue()

    asyncio.run(
        _worker(store, FakeNerRepository(), FakeEntityRegistry(), queue).handle_message(
            message(job_body())
        )
    )

    assert store.puts == {}
    assert _step_done(queue).reasonCode == "CHUNKS_INVALID"


def test_a_chunk_file_for_another_tenant_is_invalid() -> None:
    store = FakeArtifactStore({SOURCE_KEY: pii_chunk_artifact(["Anna Meier"], tenant="other")})
    queue = FakeQueue()

    asyncio.run(
        _worker(store, FakeNerRepository(), FakeEntityRegistry(), queue).handle_message(
            message(job_body())
        )
    )

    assert _step_done(queue).reasonCode == "CHUNKS_INVALID"


def test_an_ambiguous_name_becomes_a_review_placeholder(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    source = pii_chunk_artifact(["Anna Meier"])
    store = FakeArtifactStore({SOURCE_KEY: source})
    queue = FakeQueue()
    ner = FakeNerRepository([[_ner_span(0, 10, EntityType.PERSON)]])
    registry = FakeEntityRegistry(
        [
            RegistryEntity("e1", "Person_1", frozenset({"person:ann", "person:mei"})),
            RegistryEntity("e2", "Person_2", frozenset({"person:ann", "person:mei"})),
        ]
    )

    asyncio.run(_worker(store, ner, registry, queue).handle_message(message(job_body())))

    assert _output_text(store) == "<Review_1>"
    assert json.loads(store.puts[OUTPUT_KEY])["chunks"][0]["entityIds"] == []
    assert registry.created == []
    assert "in_review=1" in caplog.text


def test_a_review_mention_audits_the_same_counts_on_first_run_and_redelivery() -> None:
    source = pii_chunk_artifact(["Anna Meier"])
    ner = FakeNerRepository([[_ner_span(0, 10, EntityType.PERSON)]])
    registry = FakeEntityRegistry(
        [
            RegistryEntity("e1", "Person_1", frozenset({"person:ann", "person:mei"})),
            RegistryEntity("e2", "Person_2", frozenset({"person:ann", "person:mei"})),
        ]
    )
    first_store = FakeArtifactStore({SOURCE_KEY: source})
    first_audit = FakeAuditRepository()

    asyncio.run(
        _worker(first_store, ner, registry, FakeQueue(), first_audit).handle_message(
            message(job_body())
        )
    )

    derived_store = FakeArtifactStore(
        {
            SOURCE_KEY: source,
            OUTPUT_KEY: pii_chunk_artifact([_output_text(first_store)]),
        }
    )
    derived_audit = FakeAuditRepository()
    asyncio.run(
        _worker(
            derived_store, FakeNerRepository(), FakeEntityRegistry(), FakeQueue(), derived_audit
        ).handle_message(message(job_body()))
    )

    assert first_audit.entries[0].counts == {"inReview": 1, "chunks": 1}
    assert derived_audit.entries[0].counts == first_audit.entries[0].counts


def test_repeating_a_new_name_creates_one_entity_and_one_placeholder() -> None:
    source = pii_chunk_artifact(["Anna Meier", "Anna Meier"])
    store = FakeArtifactStore({SOURCE_KEY: source})
    ner = FakeNerRepository(
        [
            [_ner_span(0, 10, EntityType.PERSON)],
            [_ner_span(0, 10, EntityType.PERSON)],
        ]
    )
    registry = FakeEntityRegistry(created_placeholders=["Person_1"])

    asyncio.run(_worker(store, ner, registry, FakeQueue()).handle_message(message(job_body())))

    payload = json.loads(store.puts[OUTPUT_KEY])
    assert [chunk["text"] for chunk in payload["chunks"]] == ["<Person_1>", "<Person_1>"]
    assert len(registry.created) == 1


def test_entity_ids_are_unique_per_chunk() -> None:
    text = "Anna Meier and Anna Meier signed."
    source = pii_chunk_artifact([text])
    store = FakeArtifactStore({SOURCE_KEY: source})
    second = text.rindex("Anna Meier")
    ner = FakeNerRepository(
        [
            [
                _ner_span(0, 10, EntityType.PERSON),
                _ner_span(second, second + 10, EntityType.PERSON),
            ]
        ]
    )
    registry = FakeEntityRegistry(created_placeholders=["Person_1"])

    asyncio.run(_worker(store, ner, registry, FakeQueue()).handle_message(message(job_body())))

    payload = json.loads(store.puts[OUTPUT_KEY])
    assert payload["chunks"][0]["text"] == "<Person_1> and <Person_1> signed."
    assert payload["chunks"][0]["entityIds"] == ["entity-0"]


def test_entity_ids_are_collected_for_each_chunk() -> None:
    source = pii_chunk_artifact(["Anna Meier signed.", "CH93 0076 2011 6238 5295 7"])
    store = FakeArtifactStore({SOURCE_KEY: source})
    ner = FakeNerRepository([[_ner_span(0, 10, EntityType.PERSON)], []])
    registry = FakeEntityRegistry(created_placeholders=["Person_1", "Iban_1"])

    asyncio.run(_worker(store, ner, registry, FakeQueue()).handle_message(message(job_body())))

    payload = json.loads(store.puts[OUTPUT_KEY])
    assert payload["chunks"][0]["entityIds"] == ["entity-0"]
    assert payload["chunks"][1]["entityIds"] == ["entity-1"]
    assert payload["chunks"][0]["text"] == "<Person_1> signed."
    assert payload["chunks"][1]["text"] == "<Iban_1>"


def test_a_known_name_reuses_its_registry_placeholder() -> None:
    source = pii_chunk_artifact(["Anna Meier"])
    store = FakeArtifactStore({SOURCE_KEY: source})
    ner = FakeNerRepository([[_ner_span(0, 10, EntityType.PERSON)]])
    registry = FakeEntityRegistry(
        [RegistryEntity("e1", "Person_17", frozenset({"person:ann", "person:mei"}))]
    )

    asyncio.run(_worker(store, ner, registry, FakeQueue()).handle_message(message(job_body())))

    assert _output_text(store) == "<Person_17>"
    assert registry.created == []


def test_a_ner_failure_is_transient_and_writes_nothing() -> None:
    store = FakeArtifactStore({SOURCE_KEY: pii_chunk_artifact(["Anna Meier"])})
    queue = FakeQueue()
    ner = FakeNerRepository(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "ner down"))

    with pytest.raises(TransientError):
        asyncio.run(
            _worker(store, ner, FakeEntityRegistry(), queue).handle_message(message(job_body()))
        )

    assert store.puts == {}
    assert queue.messages == []


def test_a_registry_failure_is_transient_and_writes_nothing() -> None:
    store = FakeArtifactStore({SOURCE_KEY: pii_chunk_artifact(["Anna Meier"])})
    queue = FakeQueue()
    ner = FakeNerRepository([[_ner_span(0, 10, EntityType.PERSON)]])
    registry = FakeEntityRegistry(
        lookup_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "registry down")
    )

    with pytest.raises(TransientError):
        asyncio.run(_worker(store, ner, registry, queue).handle_message(message(job_body())))

    assert store.puts == {}
    assert queue.messages == []


def test_a_registry_inconsistent_result_is_transient() -> None:
    class ShortRegistry(FakeEntityRegistry):
        async def find_or_create(
            self,
            tenant: str,
            entities: Any,
        ) -> list[RegistryEntity]:
            return []

    store = FakeArtifactStore({SOURCE_KEY: pii_chunk_artifact(["Anna Meier"])})
    ner = FakeNerRepository([[_ner_span(0, 10, EntityType.PERSON)]])

    with pytest.raises(TransientError):
        asyncio.run(
            _worker(store, ner, ShortRegistry(), FakeQueue()).handle_message(message(job_body()))
        )


def test_a_non_redaction_job_is_rejected() -> None:
    worker = _worker(
        FakeArtifactStore(),
        FakeNerRepository(),
        FakeEntityRegistry(),
        FakeQueue(),
    )

    with pytest.raises(PermanentError) as caught:
        asyncio.run(worker.handle_message(message(job_body(step="EXTRACT"))))

    assert caught.value.code is ErrorCode.VALIDATION_FAILED


def test_no_detected_value_reaches_the_log(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    seeded = (
        "Anna Beispiel paid CH93 0076 2011 6238 5295 7 and 756.1234.5678.97 "
        "from +41 44 000 00 00, anna.beispiel@example.test, born 01.02.1980, "
        "at Acme AG in Zürich."
    )
    spans = [
        _ner_span(0, 13, EntityType.PERSON),
        _ner_span(
            seeded.index("Acme AG"),
            seeded.index("Acme AG") + len("Acme AG"),
            EntityType.ORGANIZATION,
        ),
        _ner_span(
            seeded.index("Zürich"),
            seeded.index("Zürich") + len("Zürich"),
            EntityType.ADDRESS,
        ),
    ]
    store = FakeArtifactStore({SOURCE_KEY: pii_chunk_artifact([seeded])})
    ner = FakeNerRepository([spans])

    asyncio.run(
        _worker(store, ner, FakeEntityRegistry(), FakeQueue()).handle_message(message(job_body()))
    )

    for raw in (
        "Anna Beispiel",
        "CH93",
        "756.1234.5678.97",
        "+41 44",
        "anna.beispiel",
        "01.02.1980",
        "Acme AG",
        "Zürich",
    ):
        assert raw not in caplog.text
    assert "redaction_counts" in caplog.text


@pytest.mark.parametrize(
    "name",
    ["Anna Beispiel", "Jean Dupont", "Mario Rossi", "Jan Nowak"],
)
def test_a_multilingual_name_is_redacted(name: str) -> None:
    text = f"Customer {name} signed."
    start = text.index(name)
    store = FakeArtifactStore({SOURCE_KEY: pii_chunk_artifact([text])})
    ner = FakeNerRepository([[_ner_span(start, start + len(name), EntityType.PERSON)]])
    registry = FakeEntityRegistry(created_placeholders=["Person_1"])

    asyncio.run(_worker(store, ner, registry, FakeQueue()).handle_message(message(job_body())))

    assert _output_text(store) == "Customer <Person_1> signed."
    assert name not in _output_text(store)


@pytest.mark.parametrize(
    "text",
    [
        "Die Richtlinie gilt ab dem 1. Januar 2025.",
        "La politique s'applique à partir du 1er janvier 2025.",
        "La politica si applica dal 1 gennaio 2025.",
        "Polityka ma zastosowanie od 1 stycznia 2025.",
    ],
)
def test_non_pii_language_text_is_left_unchanged(text: str) -> None:
    store = FakeArtifactStore({SOURCE_KEY: pii_chunk_artifact([text])})
    registry = FakeEntityRegistry()

    asyncio.run(
        _worker(store, FakeNerRepository(), registry, FakeQueue()).handle_message(
            message(job_body())
        )
    )

    assert _output_text(store) == text
    assert registry.lookups == []
    assert registry.created == []


def test_new_entity_carries_only_the_type_value_and_keys() -> None:
    source = pii_chunk_artifact(["Anna Meier"])
    store = FakeArtifactStore({SOURCE_KEY: source})
    ner = FakeNerRepository([[_ner_span(0, 10, EntityType.PERSON)]])
    registry = FakeEntityRegistry(created_placeholders=["Person_1"])

    asyncio.run(_worker(store, ner, registry, FakeQueue()).handle_message(message(job_body())))

    assert registry.created == [
        NewEntity(
            type=EntityType.PERSON,
            value="Anna Meier",
            keys=frozenset({"person:ann", "person:mei"}),
        )
    ]


def test_duplicate_registry_candidates_do_not_create_a_false_tie() -> None:
    source = pii_chunk_artifact(["Anna Meier"])
    store = FakeArtifactStore({SOURCE_KEY: source})
    ner = FakeNerRepository([[_ner_span(0, 10, EntityType.PERSON)]])
    candidate = RegistryEntity(
        "e1",
        "Person_1",
        frozenset({"person:ann", "person:mei"}),
    )
    registry = FakeEntityRegistry([candidate, candidate])

    asyncio.run(_worker(store, ner, registry, FakeQueue()).handle_message(message(job_body())))

    assert _output_text(store) == "<Person_1>"


def test_section_path_and_core_offsets_survive_redaction() -> None:
    raw = json.loads(pii_chunk_artifact(["A child chunk with synthetic content."]))
    raw["chunks"][0]["core"] = [0, 12]
    source = json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    store = FakeArtifactStore({SOURCE_KEY: source})

    asyncio.run(
        _worker(store, FakeNerRepository(), FakeEntityRegistry(), FakeQueue()).handle_message(
            message(job_body())
        )
    )

    payload = json.loads(store.puts[OUTPUT_KEY])
    assert payload["chunks"][0]["sectionPath"] == ["1 Introduction"]
    assert payload["chunks"][0]["core"] == [0, 12]


def test_core_offsets_are_remapped_through_redaction() -> None:
    text = "Anna Meier paid the fee"
    raw = json.loads(pii_chunk_artifact([text]))
    raw["chunks"][0]["core"] = [5, len(text)]
    source = json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    store = FakeArtifactStore({SOURCE_KEY: source})
    ner = FakeNerRepository([[_ner_span(0, 10, EntityType.PERSON)]])
    registry = FakeEntityRegistry(created_placeholders=["Person_999"])

    asyncio.run(_worker(store, ner, registry, FakeQueue()).handle_message(message(job_body())))

    payload = json.loads(store.puts[OUTPUT_KEY])
    assert payload["chunks"][0]["text"] == "<Person_999> paid the fee"
    assert payload["chunks"][0]["core"] == [0, 25]


def test_a_single_window_core_maps_to_the_whole_redacted_text() -> None:
    text = "Anna Meier paid the fee"
    raw = json.loads(pii_chunk_artifact([text]))
    raw["chunks"][0]["core"] = [0, len(text)]
    source = json.dumps(raw, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    store = FakeArtifactStore({SOURCE_KEY: source})
    ner = FakeNerRepository([[_ner_span(0, 10, EntityType.PERSON)]])
    registry = FakeEntityRegistry(created_placeholders=["Person_999"])

    asyncio.run(_worker(store, ner, registry, FakeQueue()).handle_message(message(job_body())))

    payload = json.loads(store.puts[OUTPUT_KEY])
    assert payload["chunks"][0]["core"] == [0, len(payload["chunks"][0]["text"])]
