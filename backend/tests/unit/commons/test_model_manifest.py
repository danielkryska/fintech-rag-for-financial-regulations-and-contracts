from __future__ import annotations

import json
from typing import Any

import pytest

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.model_manifest import (
    build_active_manifest,
    parse_active_manifest,
    sha256_hex,
    verify_file,
)


def test_the_manifest_records_the_hash_and_size_of_every_file() -> None:
    manifest = build_active_manifest(
        {"risk": {"model.onnx": b"model-bytes", "metrics.json": b"{}"}},
        version=2,
    )

    files = manifest["models"]["risk"]["files"]
    assert manifest["format"] == 1
    assert manifest["version"] == 2
    assert manifest["signed"] is False
    assert files["model.onnx"] == {"sha256": sha256_hex(b"model-bytes"), "size": 11}
    assert files["metrics.json"]["size"] == 2


def test_an_empty_manifest_is_rejected() -> None:
    with pytest.raises(PermanentError) as raised:
        build_active_manifest({}, version=1)

    assert raised.value.code is ErrorCode.VALIDATION_FAILED


def test_a_non_positive_version_is_rejected() -> None:
    with pytest.raises(PermanentError):
        build_active_manifest({"risk": {"model.onnx": b"x"}}, version=0)


def test_parse_rejects_malformed_manifests() -> None:
    with pytest.raises(PermanentError):
        parse_active_manifest(b"not json")
    with pytest.raises(PermanentError):
        parse_active_manifest(b"{}")
    with pytest.raises(PermanentError):
        parse_active_manifest(b'{"version": 1, "models": {}}')


def test_parse_accepts_a_built_manifest() -> None:
    manifest = build_active_manifest({"risk": {"model.onnx": b"x"}}, version=1)

    parsed = parse_active_manifest(json.dumps(manifest).encode("utf-8"))

    assert parsed["version"] == 1


def test_verify_accepts_a_matching_file() -> None:
    data = b"model-bytes"
    verify_file(data, {"sha256": sha256_hex(data), "size": len(data)})


def test_verify_rejects_a_hash_or_size_mismatch() -> None:
    with pytest.raises(PermanentError):
        verify_file(b"other", {"sha256": sha256_hex(b"model-bytes"), "size": 11})
    with pytest.raises(PermanentError):
        verify_file(b"model-bytes", {"sha256": "0" * 64, "size": 11})
    with pytest.raises(PermanentError):
        verify_file(b"model-bytes", {"sha256": sha256_hex(b"model-bytes")})  # type: ignore[arg-type]


def test_malformed_file_entries_are_rejected() -> None:
    entry: dict[str, Any] = {"sha256": 1, "size": "many"}

    with pytest.raises(PermanentError):
        verify_file(b"x", entry)
