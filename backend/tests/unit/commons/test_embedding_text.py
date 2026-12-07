from __future__ import annotations

from rag.commons.embedding_text import (
    content_hash,
    core_text,
    embedding_content_hash,
    embedding_text,
)
from rag.contracts.dtos import DocumentStatus
from rag.temp_reg_worker.business.manifest import build_manifest
from rag.temp_reg_worker.models import ChunkDocument, DocumentInfo


def test_content_hash_normalises_unicode_and_whitespace() -> None:
    assert content_hash("Café   name") == content_hash("Café name")
    assert content_hash("a\tb\nc") == content_hash("a b c")
    assert content_hash("a b") != content_hash("a  b  c")


def test_embedding_text_renders_the_section_path_then_the_core() -> None:
    text = "overlap-head core text overlap-tail"
    start = text.index("core")
    end = start + len("core text")

    rendered = embedding_text(("1 Introduction", "1.1 Scope"), text, (start, end))

    assert rendered == "1 Introduction > 1.1 Scope\n\ncore text"


def test_a_missing_core_uses_the_whole_text() -> None:
    assert core_text("whole text", None) == "whole text"
    assert embedding_text(("Section",), "whole text", None) == "Section\n\nwhole text"


def test_the_core_changes_the_hash() -> None:
    text = "head core tail"
    start = text.index("core")
    end = start + len("core")

    assert embedding_content_hash(("S",), text, (start, end)) != embedding_content_hash(
        ("S",), text, None
    )


def test_the_manifest_and_the_worker_compute_the_same_hash() -> None:
    text = "overlap-head core text overlap-tail"
    start = text.index("core")
    end = start + len("core text")
    document = DocumentInfo(
        doc_id="doc-1",
        version=1,
        tenant="acme",
        acl_groups=("/acme/geneva",),
        doc_class="regulated",
        status=DocumentStatus.PROCESSED,
        archived=False,
    )
    chunks = ChunkDocument.model_validate(
        {
            "docId": "doc-1",
            "version": 1,
            "tenant": "acme",
            "chunkCount": 1,
            "chunks": [
                {
                    "id": "0000000000000001",
                    "isParent": False,
                    "sectionPath": ["1 Introduction", "1.1 Scope"],
                    "core": [start, end],
                    "text": text,
                }
            ],
        }
    )

    manifest = build_manifest(document, chunks)
    child = chunks.chunks[0]
    worker_hash = embedding_content_hash(child.section_path, child.text, child.core)

    assert manifest["contentHashes"] == {"0000000000000001": worker_hash}
