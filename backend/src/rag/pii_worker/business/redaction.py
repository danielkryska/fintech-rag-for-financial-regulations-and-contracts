"""PII redaction: rewrite chunk text with deterministic typed placeholders."""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import IncomingMessage
from rag.commons.uow import AuditEntry
from rag.contracts.dtos import ProcessingJob, ProcessingStep
from rag.pii_worker.business.chunk_file import (
    ChunkFileInvalid,
    load_chunk_document,
    remap_core_offsets,
    write_chunk_document,
)
from rag.pii_worker.business.completion import emit_step_done
from rag.pii_worker.business.entity_matching import MatchDecision, mention_keys, narrow
from rag.pii_worker.business.models import EntityType, Mention
from rag.pii_worker.business.paths import pii_object_key
from rag.pii_worker.business.placeholders import (
    render_placeholder,
    replace_mentions,
    review_placeholder,
)
from rag.pii_worker.business.reasons import CHUNKS_INVALID, OBJECT_MISSING
from rag.pii_worker.business.rule_detectors import detect_rules
from rag.pii_worker.business.span_merge import merge_spans
from rag.pii_worker.repositories.artifact_store import ArtifactStoreRepository
from rag.pii_worker.repositories.ner import NerRepository
from rag.pii_worker.repositories.registry import (
    EntityRegistryRepository,
    NewEntity,
    RegistryEntity,
)
from rag.pii_worker.uow import Artifact, PiiWorkerUnitOfWork

logger = logging.getLogger(__name__)

AUDIT_STAGE = "redaction"
_PLACEHOLDER = re.compile(r"<([A-Za-z]+)_\d+>")

UnitOfWorkFactory = Callable[[], PiiWorkerUnitOfWork]


@dataclass(frozen=True, slots=True)
class _PreparedMention:
    mention: Mention
    keys: frozenset[str]


class PiiRedactionWorker:
    def __init__(
        self,
        store: ArtifactStoreRepository,
        ner: NerRepository,
        registry: EntityRegistryRepository,
        unit_of_work_factory: UnitOfWorkFactory,
    ) -> None:
        self._store = store
        self._ner = ner
        self._registry = registry
        self._unit_of_work_factory = unit_of_work_factory

    async def handle_message(self, message: IncomingMessage) -> None:
        job = message.parse_body(ProcessingJob)
        if job.step is not ProcessingStep.REDACT:
            raise PermanentError(ErrorCode.VALIDATION_FAILED, "the job is not a redaction step")
        unit_of_work = self._unit_of_work_factory()
        try:
            await self._process(job, message, unit_of_work)
            await unit_of_work.commit()
        except BaseException:
            await unit_of_work.rollback()
            raise

    async def _process(
        self,
        job: ProcessingJob,
        message: IncomingMessage,
        unit_of_work: PiiWorkerUnitOfWork,
    ) -> None:
        output_key = pii_object_key(job.docId, job.version)
        if await self._store.exists(output_key):
            existing_counts = await self._existing_counts(output_key)
            unit_of_work.add_audit(_audit_entry(job, existing_counts))
            emit_step_done(job, "succeeded", None, output_key, message, unit_of_work)
            return
        try:
            data = await self._store.get(job.sourceKey)
        except PermanentError as exc:
            if exc.code is ErrorCode.NOT_FOUND:
                emit_step_done(job, "failed", OBJECT_MISSING, None, message, unit_of_work)
                return
            raise
        try:
            document, raw = load_chunk_document(
                data,
                doc_id=job.docId,
                version=job.version,
                tenant=job.tenant,
            )
        except ChunkFileInvalid:
            emit_step_done(job, "failed", CHUNKS_INVALID, None, message, unit_of_work)
            return

        texts = [chunk.text for chunk in document.chunks]
        ner_spans = await self._ner.detect(texts)
        if len(ner_spans) != len(texts):
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the NER provider returned an inconsistent result",
            )
        prepared = [
            [_prepare(mention) for mention in merge_spans(text, [detect_rules(text), spans])]
            for text, spans in zip(texts, ner_spans, strict=True)
        ]
        flat = [mention for group in prepared for mention in group]
        placeholders, in_review, entities_by_placeholder = await self._resolve(job.tenant, flat)

        counts: Counter[str] = Counter()
        redacted_texts: list[str] = []
        replacements_by_chunk: list[list[tuple[int, int, str]]] = []
        entity_ids_by_chunk: list[list[str]] = []
        cursor = 0
        for group, text in zip(prepared, texts, strict=True):
            replacements: list[tuple[int, int, str]] = []
            for mention in group:
                placeholder = placeholders[cursor]
                replacements.append((mention.mention.start, mention.mention.end, placeholder))
                # A review placeholder is counted only in inReview; the derived
                # redelivery counts work from the same placeholders, so both paths agree.
                if not placeholder.startswith("<Review_"):
                    counts[mention.mention.type.value] += 1
                cursor += 1
            replacements_by_chunk.append(replacements)
            redacted_texts.append(replace_mentions(text, replacements))
            entity_ids_by_chunk.append(
                sorted(
                    {
                        entities_by_placeholder[placeholder]
                        for _, _, placeholder in replacements
                        if placeholder in entities_by_placeholder
                    }
                )
            )
        try:
            remap_core_offsets(raw, replacements_by_chunk, redacted_texts)
            output = write_chunk_document(raw, redacted_texts, entity_ids_by_chunk)
        except ChunkFileInvalid:
            emit_step_done(job, "failed", CHUNKS_INVALID, None, message, unit_of_work)
            return

        logger.info(
            "pii_worker redaction_counts=%s in_review=%d chunks=%d",
            dict(sorted(counts.items())),
            in_review,
            len(redacted_texts),
        )
        audit_counts = dict(counts)
        audit_counts["inReview"] = in_review
        audit_counts["chunks"] = len(redacted_texts)
        unit_of_work.add_audit(_audit_entry(job, audit_counts))
        unit_of_work.stage_artifact(Artifact(key=output_key, body=output))
        emit_step_done(job, "succeeded", None, output_key, message, unit_of_work)

    async def _existing_counts(self, output_key: str) -> dict[str, int]:
        try:
            data = await self._store.get(output_key)
        except PermanentError:
            return {}
        return _placeholder_counts(data)

    async def _resolve(
        self,
        tenant: str,
        mentions: Sequence[_PreparedMention],
    ) -> tuple[list[str], int, dict[str, str]]:
        all_keys = sorted({key for mention in mentions for key in mention.keys})
        candidates = (
            _unique_candidates(await self._registry.lookup(tenant, all_keys)) if all_keys else []
        )

        slots: list[str | None] = [None] * len(mentions)
        new_indexes: dict[int, int] = {}
        new_entities: list[NewEntity] = []
        created_by_key: dict[tuple[EntityType, frozenset[str]], int] = {}
        entities_by_placeholder: dict[str, str] = {}
        in_review = 0

        for index, prepared in enumerate(mentions):
            decision, candidate = narrow(prepared.keys, candidates)
            if decision is MatchDecision.MATCHED and candidate is not None:
                slot = render_placeholder(candidate.placeholder)
                slots[index] = slot
                entities_by_placeholder[slot] = candidate.entity_id
            elif decision is MatchDecision.AMBIGUOUS:
                in_review += 1
                slots[index] = review_placeholder(in_review)
            else:
                dedupe_key = (prepared.mention.type, prepared.keys)
                if dedupe_key not in created_by_key:
                    created_by_key[dedupe_key] = len(new_entities)
                    new_entities.append(
                        NewEntity(
                            type=prepared.mention.type,
                            value=prepared.mention.text,
                            keys=prepared.keys,
                        )
                    )
                new_indexes[index] = created_by_key[dedupe_key]

        if new_entities:
            created = await self._registry.find_or_create(tenant, new_entities)
            if len(created) != len(new_entities):
                raise TransientError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "the entity registry returned an inconsistent result",
                )
            for index, new_index in new_indexes.items():
                slot = render_placeholder(created[new_index].placeholder)
                slots[index] = slot
                entities_by_placeholder[slot] = created[new_index].entity_id

        resolved: list[str] = []
        for candidate_slot in slots:
            if candidate_slot is None:
                raise TransientError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "the entity registry returned no placeholder",
                )
            resolved.append(candidate_slot)
        return resolved, in_review, entities_by_placeholder


def _prepare(mention: Mention) -> _PreparedMention:
    return _PreparedMention(mention=mention, keys=mention_keys(mention))


def _audit_entry(job: ProcessingJob, counts: dict[str, int]) -> AuditEntry:
    return AuditEntry(
        tenant=job.tenant,
        stage=AUDIT_STAGE,
        outcome="ok",
        doc_id=job.docId,
        doc_version=job.version,
        counts=dict(sorted(counts.items())),
    )


def _placeholder_counts(data: bytes) -> dict[str, int]:
    try:
        payload = json.loads(data)
    except ValueError:
        return {}
    chunks = payload.get("chunks") if isinstance(payload, dict) else None
    if not isinstance(chunks, list):
        return {}
    counts: Counter[str] = Counter()
    for chunk in chunks:
        text = chunk.get("text") if isinstance(chunk, dict) else None
        if not isinstance(text, str):
            continue
        for match in _PLACEHOLDER.finditer(text):
            counts[match.group(1)] += 1
    counts["inReview"] = counts.pop("Review", 0)
    counts["chunks"] = len(chunks)
    return dict(counts)


def _unique_candidates(
    candidates: Sequence[RegistryEntity],
) -> list[RegistryEntity]:
    unique: dict[str, RegistryEntity] = {}
    for candidate in candidates:
        unique.setdefault(candidate.entity_id, candidate)
    return list(unique.values())


__all__ = ["PiiRedactionWorker"]
