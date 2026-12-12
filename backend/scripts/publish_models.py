"""Publish a staged classifier bundle to ``rag-classifier-models``.

The bundle is one directory per model (``guard/``, ``nli/``, ``risk/``) under
``--source-dir``. This script hashes every file, writes the bucket-level
``active.json``, and uploads the files under ``<model>/<filename>``.

KMS signing is used when ``--signing-key-arn`` is given; without it ``active.json``
records ``signed: false`` and the SHA-256 values remain the integrity check.
Encryption at rest uses SSE-KMS when ``--sse-kms-key`` is given.

    poetry run python scripts/publish_models.py \
        --source-dir dist/classifier-models --bucket rag-classifier-models \
        --version 1 --signing-key-arn <key-arn>
"""

from __future__ import annotations

import argparse
import base64
import json
from collections.abc import Mapping
from pathlib import Path

from rag.commons.model_manifest import ACTIVE_MANIFEST, build_active_manifest
from rag.commons.settings import Settings

MODEL_NAMES = ("guard", "nli", "risk")
_SIGNING_ALGORITHM = "RSASSA_PSS_SHA_256"


def read_models(source: Path) -> dict[str, dict[str, bytes]]:
    models: dict[str, dict[str, bytes]] = {}
    for name in MODEL_NAMES:
        directory = source / name
        if not directory.is_dir():
            continue
        files = {
            path.name: path.read_bytes() for path in sorted(directory.iterdir()) if path.is_file()
        }
        if files:
            models[name] = files
    if not models:
        raise SystemExit(f"no model directories found under {source}")
    return models


def sign_manifest(
    manifest: Mapping[str, object],
    signature: bytes,
    key_arn: str,
) -> dict[str, object]:
    signed = dict(manifest)
    signed["signed"] = True
    signed["signature"] = base64.b64encode(signature).decode("ascii")
    signed["signingKeyArn"] = key_arn
    return signed


def canonical_manifest(manifest: Mapping[str, object]) -> bytes:
    unsigned = {
        key: value
        for key, value in manifest.items()
        if key not in {"signed", "signature", "signingKeyArn"}
    }
    return json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _client(settings: Settings) -> object:
    import boto3  # noqa: PLC0415 - script-only dependency

    kwargs: dict[str, object] = {"region_name": settings.aws_region}
    if settings.aws_endpoint_url:
        kwargs["endpoint_url"] = settings.aws_endpoint_url
    if settings.aws_access_key_id is not None:
        kwargs["aws_access_key_id"] = settings.aws_access_key_id.get_secret_value()
    if settings.aws_secret_access_key is not None:
        kwargs["aws_secret_access_key"] = settings.aws_secret_access_key.get_secret_value()
    return boto3.client("s3", **kwargs)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--bucket", default="rag-classifier-models")
    parser.add_argument("--version", type=int, default=1)
    parser.add_argument("--signing-key-arn", default="")
    parser.add_argument("--sse-kms-key", default="")
    args = parser.parse_args()

    models = read_models(args.source_dir)
    manifest: dict[str, object] = build_active_manifest(models, version=args.version)
    client = _client(Settings.from_env())
    extra: dict[str, object] = {}
    if args.sse_kms_key:
        extra = {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": args.sse_kms_key}
    if args.signing_key_arn:
        response = client.sign(  # type: ignore[attr-defined]
            KeyId=args.signing_key_arn,
            Message=canonical_manifest(manifest),
            MessageType="RAW",
            SigningAlgorithm=_SIGNING_ALGORITHM,
        )
        manifest = sign_manifest(manifest, response["Signature"], args.signing_key_arn)

    for name, files in models.items():
        for filename, data in files.items():
            client.put_object(  # type: ignore[attr-defined]
                Bucket=args.bucket,
                Key=f"{name}/{filename}",
                Body=data,
                ContentType="application/octet-stream",
                **extra,
            )
    client.put_object(  # type: ignore[attr-defined]
        Bucket=args.bucket,
        Key=ACTIVE_MANIFEST,
        Body=json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8"),
        ContentType="application/json",
        **extra,
    )
    print(
        f"published models={','.join(sorted(models))} version={args.version} "
        f"signed={str(bool(args.signing_key_arn)).lower()} bucket={args.bucket}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
