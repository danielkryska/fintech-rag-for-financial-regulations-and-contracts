from __future__ import annotations

import pytest
from retrieve_fakes import make_entitlements, make_prepared

from rag.commons.errors import ErrorCode, PermanentError
from rag.retrieve_rerank.business.filters import allowed_classes, build_filters


def test_filters_carry_the_tenant_sorted_groups_and_selected_files() -> None:
    job = make_prepared(
        entitlements=make_entitlements(groups=["/acme/zurich", "/acme/geneva"]),
        fileIds=["doc-b", "doc-a"],
    )

    filters = build_filters(job)

    assert filters.tenant == "acme"
    assert filters.aclGroups == ["/acme/geneva", "/acme/zurich"]
    assert filters.docIds == ["doc-b", "doc-a"]
    assert filters.docClass is None


def test_empty_file_selection_means_no_doc_id_filter() -> None:
    assert build_filters(make_prepared(fileIds=[])).docIds is None
    assert build_filters(make_prepared(fileIds=None)).docIds is None


def test_a_single_class_is_expressed_as_the_doc_class_filter() -> None:
    job = make_prepared(entitlements=make_entitlements(classes=["regulated"]))

    assert build_filters(job).docClass == "regulated"


def test_a_multi_class_set_uses_no_single_class_filter() -> None:
    job = make_prepared(entitlements=make_entitlements(classes=["general", "client"]))

    assert build_filters(job).docClass is None
    assert allowed_classes(job) == frozenset({"general", "client"})


def test_empty_groups_fail_closed() -> None:
    with pytest.raises(PermanentError) as raised:
        build_filters(make_prepared(entitlements=make_entitlements(groups=[])))

    assert raised.value.code is ErrorCode.ENTITLEMENT_MISSING


def test_empty_classes_fail_closed() -> None:
    with pytest.raises(PermanentError) as raised:
        build_filters(make_prepared(entitlements=make_entitlements(classes=[])))

    assert raised.value.code is ErrorCode.ENTITLEMENT_MISSING
