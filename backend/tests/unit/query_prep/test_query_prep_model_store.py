from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from botocore.exceptions import ClientError

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.model_manifest import build_active_manifest
from rag.commons.model_store import ModelArtifactRepository

BUCKET = "rag-classifier-models"


class FakeBody:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def read(self) -> bytes:
        return self._data


class FakeS3:
    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = objects
        self.calls: list[str] = []

    async def __aenter__(self) -> FakeS3:
        return self

    async def __aexit__(self, *args: object) -> bool:
        return False

    async def get_object(self, *, Bucket: str, Key: str) -> dict[str, Any]:
        self.calls.append(Key)
        if Key not in self.objects:
            raise ClientError(
                {"Error": {"Code": "NoSuchKey", "Message": "missing"}},
                "GetObject",
            )
        return {"Body": FakeBody(self.objects[Key])}


class FakeSession:
    def __init__(self, client: FakeS3) -> None:
        self._client = client

    def client(self, service_name: str, **overrides: Any) -> FakeS3:
        return self._client


def _repository(client: FakeS3) -> ModelArtifactRepository:
    return ModelArtifactRepository(FakeSession(client), BUCKET)  # type: ignore[arg-type]


def _objects(model: bytes = b"model-bytes") -> dict[str, bytes]:
    manifest = build_active_manifest({"risk": {"model.onnx": model}}, version=3)
    return {
        "active.json": json.dumps(manifest).encode("utf-8"),
        "risk/model.onnx": model,
    }


def test_load_reads_and_verifies_the_requested_model() -> None:
    artifact = asyncio.run(_repository(FakeS3(_objects())).load("risk"))

    assert artifact.name == "risk"
    assert artifact.version == 3
    assert artifact.files["model.onnx"] == b"model-bytes"


def test_active_version_reads_only_the_manifest() -> None:
    client = FakeS3(_objects())

    version = asyncio.run(_repository(client).active_version())

    assert version == 3
    assert client.calls == ["active.json"]


def test_a_tampered_file_is_rejected() -> None:
    objects = _objects()
    objects["risk/model.onnx"] = b"tampered"

    with pytest.raises(PermanentError) as raised:
        asyncio.run(_repository(FakeS3(objects)).load("risk"))

    assert raised.value.code is ErrorCode.VALIDATION_FAILED


def test_an_unknown_model_is_rejected() -> None:
    with pytest.raises(PermanentError):
        asyncio.run(_repository(FakeS3(_objects())).load("guard"))


def test_a_missing_manifest_is_transient() -> None:
    objects = _objects()
    del objects["active.json"]

    with pytest.raises(TransientError):
        asyncio.run(_repository(FakeS3(objects)).load("risk"))


def test_a_prefix_is_applied_to_every_key() -> None:
    objects = {f"classifiers/{key}": value for key, value in _objects().items()}
    client = FakeS3(objects)
    repository = ModelArtifactRepository(
        FakeSession(client),  # type: ignore[arg-type]
        BUCKET,
        prefix="classifiers",
    )

    asyncio.run(repository.load("risk"))

    assert client.calls == ["classifiers/active.json", "classifiers/risk/model.onnx"]
