from __future__ import annotations

import asyncio

import pytest
from bff_fakes import FakeChunks, FakeEntitlements, make_chunk, make_entitlements

from rag.bff.business.chunks import ChunkService
from rag.commons.errors import ErrorCode, PermanentError

CHUNK = "0000000000000001"
USER = "u-1017"


def _service(
    *,
    records: list | None = None,
    entitlements: FakeEntitlements | None = None,
    chunks: FakeChunks | None = None,
) -> tuple[ChunkService, FakeChunks]:
    store = chunks or FakeChunks(records if records is not None else [make_chunk()])
    return (
        ChunkService(  # type: ignore[arg-type]
            entitlements or FakeEntitlements(),
            store,  # type: ignore[arg-type]
        ),
        store,
    )


def test_an_entitled_caller_gets_the_redacted_passage() -> None:
    service, _ = _service()

    passage = asyncio.run(service.get(CHUNK, USER))

    assert passage.chunkId == CHUNK
    assert passage.docId == "doc-1"
    assert passage.title == "Liability"
    assert passage.pageStart == 3
    assert passage.pageEnd == 3
    assert "<Person_17>" in passage.text


def test_another_tenant_is_404() -> None:
    service, _ = _service(records=[make_chunk(tenant="other-tenant")])

    with pytest.raises(PermanentError) as raised:
        asyncio.run(service.get(CHUNK, USER))

    assert raised.value.code is ErrorCode.NOT_FOUND


def test_another_acl_group_is_404() -> None:
    service, _ = _service(records=[make_chunk(acl_groups=("/acme/zurich",))])

    with pytest.raises(PermanentError) as raised:
        asyncio.run(service.get(CHUNK, USER))

    assert raised.value.code is ErrorCode.NOT_FOUND


def test_an_unknown_document_class_is_404() -> None:
    service, _ = _service(records=[make_chunk(doc_class="secret")])

    with pytest.raises(PermanentError) as raised:
        asyncio.run(service.get(CHUNK, USER))

    assert raised.value.code is ErrorCode.NOT_FOUND


def test_a_missing_chunk_is_404() -> None:
    service, _ = _service(records=[])

    with pytest.raises(PermanentError) as raised:
        asyncio.run(service.get(CHUNK, USER))

    assert raised.value.code is ErrorCode.NOT_FOUND


def test_a_caller_without_groups_fails_closed() -> None:
    service, _ = _service(
        entitlements=FakeEntitlements(make_entitlements(groups=frozenset())),
    )

    with pytest.raises(PermanentError) as raised:
        asyncio.run(service.get(CHUNK, USER))

    assert raised.value.code is ErrorCode.ENTITLEMENT_MISSING


def test_an_empty_chunk_text_is_404() -> None:
    service, _ = _service(records=[make_chunk(text="   ")])

    with pytest.raises(PermanentError) as raised:
        asyncio.run(service.get(CHUNK, USER))

    assert raised.value.code is ErrorCode.NOT_FOUND


def test_a_missing_section_path_uses_the_default_title() -> None:
    service, _ = _service(records=[make_chunk(section_path=())])

    passage = asyncio.run(service.get(CHUNK, USER))

    assert passage.title == "Document"


def test_page_bounds_are_normalised() -> None:
    service, _ = _service(records=[make_chunk(page_start=0, page_end=0)])

    passage = asyncio.run(service.get(CHUNK, USER))

    assert passage.pageStart == 1
    assert passage.pageEnd == 1


def test_the_chunk_is_read_only_after_entitlements_resolve() -> None:
    entitlements = FakeEntitlements(make_entitlements(groups=frozenset()))
    service, store = _service(entitlements=entitlements)

    with pytest.raises(PermanentError):
        asyncio.run(service.get(CHUNK, USER))

    assert store.calls == []
