"""Pure validation rules: filename sanitation, ACL subset, size, object keys."""

from __future__ import annotations

import pytest

from rag.commons.errors import ErrorCode, PermanentError
from rag.file_service.business.presign import build_object_key, parse_object_key
from rag.file_service.validation import (
    require_acl_subset,
    require_size,
    sanitise_filename,
)


def test_sanitise_filename_keeps_a_plain_name() -> None:
    assert sanitise_filename("policy-2026-01.pdf") == "policy-2026-01.pdf"


def test_sanitise_filename_strips_a_traversal_path() -> None:
    assert sanitise_filename("..\\..\\evil.pdf") == "evil.pdf"
    assert sanitise_filename("/etc/passwd.pdf") == "passwd.pdf"


def test_sanitise_filename_replaces_unsafe_characters() -> None:
    assert sanitise_filename("policy:(final)?.pdf") == "policy_final_.pdf"


def test_sanitise_filename_rejects_an_empty_result() -> None:
    with pytest.raises(PermanentError) as caught:
        sanitise_filename("   ")

    assert caught.value.code == ErrorCode.VALIDATION_FAILED


def test_sanitise_filename_truncates_to_255_keeping_the_extension() -> None:
    name = sanitise_filename(f"{'a' * 400}.pdf")

    assert len(name) == 255
    assert name.endswith(".pdf")


def test_require_acl_subset_accepts_caller_groups() -> None:
    require_acl_subset(["/acme/geneva"], {"/acme/geneva", "/acme"})


def test_require_acl_subset_rejects_an_unknown_group() -> None:
    with pytest.raises(PermanentError) as caught:
        require_acl_subset(["/acme/zurich"], {"/acme/geneva"})

    assert caught.value.code == ErrorCode.FORBIDDEN


def test_require_size_rejects_zero_and_oversize() -> None:
    for size in (0, 101):
        with pytest.raises(PermanentError) as caught:
            require_size(size, 100)
        assert caught.value.code == ErrorCode.VALIDATION_FAILED
    require_size(100, 100)


def test_build_object_key_uses_the_canonical_prefix() -> None:
    assert (
        build_object_key(tenant="acme", doc_id="doc-1", version=1, filename="policy.pdf")
        == "raw/acme/doc-1/1/policy.pdf"
    )


def test_parse_object_key_round_trips() -> None:
    target = parse_object_key("raw/acme/doc-1/1/policy.pdf")

    assert target is not None
    assert (target.tenant, target.doc_id, target.version) == ("acme", "doc-1", 1)
    assert target.filename == "policy.pdf"


def test_parse_object_key_decodes_url_encoding() -> None:
    target = parse_object_key("raw/acme/doc-1/1/policy%20final.pdf")

    assert target is not None
    assert target.filename == "policy final.pdf"


def test_parse_object_key_rejects_other_prefixes_and_bad_versions() -> None:
    assert parse_object_key("processed/acme/doc-1/1/policy.pdf") is None
    assert parse_object_key("raw/acme/doc-1/not-a-number/policy.pdf") is None
    assert parse_object_key("raw/acme/doc-1/0/policy.pdf") is None
    assert parse_object_key("raw/acme") is None
