"""Classifier artifact manifests.

The published bundle carries one ``active.json`` at the bucket root and one
directory per model (``guard/``, ``nli/``, ``risk/``). Every file is addressed
by the SHA-256 recorded in the manifest, so a loader can reject a corrupted or
partially replaced artifact.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from rag.commons.errors import ErrorCode, PermanentError

ACTIVE_MANIFEST = "active.json"
MANIFEST_FORMAT = 1


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_active_manifest(
    models: Mapping[str, Mapping[str, bytes]],
    *,
    version: int,
    signed: bool = False,
) -> dict[str, Any]:
    if version < 1:
        raise PermanentError(ErrorCode.VALIDATION_FAILED, "the model version must be at least 1")
    if not models:
        raise PermanentError(ErrorCode.VALIDATION_FAILED, "the manifest has no models")
    return {
        "format": MANIFEST_FORMAT,
        "version": version,
        "models": {
            name: {
                "files": {
                    filename: {"sha256": sha256_hex(data), "size": len(data)}
                    for filename, data in sorted(files.items())
                }
            }
            for name, files in sorted(models.items())
        },
        "signed": signed,
    }


def parse_active_manifest(data: bytes) -> dict[str, Any]:
    try:
        payload: Any = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the classifier manifest is not valid JSON",
            cause=exc,
        ) from exc
    if not isinstance(payload, dict):
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the classifier manifest is not an object",
        )
    version = payload.get("version")
    models = payload.get("models")
    if not isinstance(version, int) or version < 1 or not isinstance(models, dict) or not models:
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the classifier manifest has no version or models",
        )
    return payload


def verify_file(data: bytes, expected: Mapping[str, Any]) -> None:
    expected_hash = expected.get("sha256")
    expected_size = expected.get("size")
    if not isinstance(expected_hash, str) or not isinstance(expected_size, int):
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the classifier manifest file entry is malformed",
        )
    if len(data) != expected_size or sha256_hex(data) != expected_hash:
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "a classifier artifact does not match its manifest hash",
        )
