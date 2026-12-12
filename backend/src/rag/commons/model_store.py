"""Read and verify the published classifier bundle from ``rag-classifier-models``.

One ``active.json`` names the models and the SHA-256 of every file. The reader
downloads only the requested model and refuses a file whose size or hash does
not match, so a half-published release cannot be loaded.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.model_manifest import ACTIVE_MANIFEST, parse_active_manifest, verify_file


@dataclass(frozen=True, slots=True)
class ModelArtifact:
    name: str
    version: int
    files: Mapping[str, bytes]


class ModelArtifactRepository:
    def __init__(self, session: AwsSessionFactory, bucket: str, *, prefix: str = "") -> None:
        self._session = session
        self._bucket = bucket
        self._prefix = prefix.strip("/")

    async def load(self, name: str) -> ModelArtifact:
        manifest = parse_active_manifest(await self._get(ACTIVE_MANIFEST))
        models = manifest["models"]
        entry = models.get(name) if isinstance(models, dict) else None
        files = entry.get("files") if isinstance(entry, dict) else None
        if not isinstance(files, dict) or not files:
            raise PermanentError(
                ErrorCode.VALIDATION_FAILED,
                "the classifier manifest does not list the requested model",
            )
        loaded: dict[str, bytes] = {}
        for filename in sorted(files):
            data = await self._get(f"{name}/{filename}")
            verify_file(data, files[filename])
            loaded[filename] = data
        return ModelArtifact(name=name, version=int(manifest["version"]), files=loaded)

    async def active_version(self) -> int:
        manifest = parse_active_manifest(await self._get(ACTIVE_MANIFEST))
        return int(manifest["version"])

    async def _get(self, key: str) -> bytes:
        full_key = f"{self._prefix}/{key}" if self._prefix else key
        try:
            async with self._session.client("s3") as client:
                response = await client.get_object(Bucket=self._bucket, Key=full_key)
                body = response["Body"]
                return bytes(await body.read())
        except ClientError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the classifier model store is unavailable",
                cause=exc,
            ) from exc
        except (KeyError, TypeError) as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the classifier model store returned an unexpected response",
                cause=exc,
            ) from exc


__all__ = ["ModelArtifact", "ModelArtifactRepository"]
