"""Runbook capability: rebuild the chunks index from the chunk store and cache.

This is not part of the Lambda path. An operator chooses the new index version
and the embedding model whose cached vectors to use; the new physical index is
loaded with refresh and replicas suspended, restored, the aliases are swapped in
one call and verified. The old index is returned so the runbook can keep it for
the retention period before deleting it.
"""

from __future__ import annotations

import argparse
import asyncio
from typing import Any

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.settings import Settings
from rag.index_writer.business.index_document import build_index_document
from rag.index_writer.models import IndexAction
from rag.index_writer.repositories.chunk_store import ChunkStoreRepository
from rag.index_writer.repositories.embedding_cache import EmbeddingVectorCacheRepository
from rag.index_writer.repositories.opensearch import OpenSearchRepository, RebuildResult


async def rebuild_index(
    *,
    chunks: ChunkStoreRepository,
    cache: EmbeddingVectorCacheRepository,
    opensearch: OpenSearchRepository,
    new_version: int,
    embedding_model: str,
) -> RebuildResult:
    actions: list[IndexAction] = []
    async for item in chunks.iter_children():
        content_hash = _string(item, "contentHash")
        vector = await cache.get(embedding_model, content_hash)
        if vector is None:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "a cached vector is missing for the rebuild",
            )
        actions.append(
            IndexAction(
                chunk_id=_string(item, "chunkId"),
                document=build_index_document(
                    chunk_id=_string(item, "chunkId"),
                    doc_id=_string(item, "docId"),
                    doc_version=_integer(item, "docVersion"),
                    tenant=_string(item, "tenant"),
                    acl_groups=_strings(item, "aclGroups"),
                    doc_class=_string(item, "docClass"),
                    section_path=_strings(item, "sectionPath"),
                    parent_id=_optional_string(item, "parentId"),
                    page_start=_integer(item, "pageStart"),
                    page_end=_integer(item, "pageEnd"),
                    entity_ids=_strings(item, "entityIds"),
                    content_hash=content_hash,
                    embedding_model=embedding_model,
                    text=_string(item, "text"),
                    vector=vector,
                ),
            )
        )
    return await opensearch.rebuild_index(new_version=new_version, actions=actions)


async def rebuild_from_settings(
    settings: Settings,
    *,
    new_version: int,
    embedding_model: str,
) -> RebuildResult:
    session = AwsSessionFactory(settings)
    return await rebuild_index(
        chunks=ChunkStoreRepository(session, settings.chunks_table),
        cache=EmbeddingVectorCacheRepository(session, settings.chunks_table),
        opensearch=OpenSearchRepository(settings),
        new_version=new_version,
        embedding_model=embedding_model,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Rebuild the chunks index into a new physical version.",
    )
    parser.add_argument("--new-version", type=int, required=True)
    parser.add_argument("--embedding-model", default="")
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    result = asyncio.run(
        rebuild_from_settings(
            settings,
            new_version=args.new_version,
            embedding_model=args.embedding_model or settings.embedding_model,
        )
    )
    print(
        f"rebuilt {result.new_index} from the chunk store; aliases swapped and verified; "
        f"keep {result.old_index} for {result.keep_days} days"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


def _string(item: dict[str, Any], name: str) -> str:
    value = item.get(name)
    if not isinstance(value, str) or not value:
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            f"a chunk item has no usable {name}",
        )
    return value


def _optional_string(item: dict[str, Any], name: str) -> str | None:
    value = item.get(name)
    return value if isinstance(value, str) and value else None


def _integer(item: dict[str, Any], name: str) -> int:
    value = item.get(name)
    if not isinstance(value, int):
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            f"a chunk item has no usable {name}",
        )
    return value


def _strings(item: dict[str, Any], name: str) -> tuple[str, ...]:
    value = item.get(name)
    if value is None:
        return ()
    if not isinstance(value, list):
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            f"a chunk item has no usable {name}",
        )
    return tuple(str(entry) for entry in value)
