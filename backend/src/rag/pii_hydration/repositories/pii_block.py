"""Encrypted PII block for the temporary keys of one question.

The block is an AES-256-GCM envelope under a KMS data key with encryption
context ``{tenant}``. Only temporary-key values travel in it; corpus
placeholders are resolved later from the entity registry. The block is opaque
to every hop and is never logged.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
from collections.abc import Mapping
from typing import Any

from botocore.exceptions import ClientError
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from rag.commons.aws import AwsSessionFactory
from rag.commons.errors import AppError, ErrorCode, PermanentError, TransientError
from rag.pii_worker.repositories.registry_store import (
    AES_GCM_NONCE_BYTES,
    DATA_KEY_SPEC,
    associated_data,
    encryption_context,
)

ENVELOPE_VERSION = 1
ALGORITHM = "AES-256-GCM"

_PERMANENT_KEY_ERRORS: dict[str, ErrorCode] = {
    "InvalidCiphertextException": ErrorCode.VALIDATION_FAILED,
    "IncorrectKeyException": ErrorCode.VALIDATION_FAILED,
    "IncorrectKeyMaterialException": ErrorCode.VALIDATION_FAILED,
    "KMSInvalidStateException": ErrorCode.VALIDATION_FAILED,
    "AccessDeniedException": ErrorCode.FORBIDDEN,
}


class PiiBlockRepository:
    def __init__(self, session: AwsSessionFactory, key_alias: str) -> None:
        self._session = session
        self._key_alias = key_alias

    async def encrypt(self, tenant: str, values: Mapping[str, str]) -> str:
        if not values:
            return ""
        async with self._session.client("kms") as kms:
            try:
                response = await kms.generate_data_key(
                    KeyId=self._key_alias,
                    KeySpec=DATA_KEY_SPEC,
                    EncryptionContext=encryption_context(tenant),
                )
            except ClientError as exc:
                raise _key_error(exc) from exc
        try:
            data_key = response["Plaintext"]
            wrapped_key = response["CiphertextBlob"]
            nonce = os.urandom(AES_GCM_NONCE_BYTES)
            plaintext = json.dumps(dict(values), sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
            ciphertext = AESGCM(data_key).encrypt(nonce, plaintext, associated_data(tenant))
        except (KeyError, TypeError, ValueError) as exc:
            raise _key_unavailable(exc) from exc
        return json.dumps(
            {
                "v": ENVELOPE_VERSION,
                "alg": ALGORITHM,
                "tenant": tenant,
                "nonce": _encode(nonce),
                "ciphertext": _encode(ciphertext),
                "wrappedKey": _encode(wrapped_key),
            },
            sort_keys=True,
            separators=(",", ":"),
        )

    async def decrypt(self, tenant: str, block: str) -> dict[str, str]:
        if not block:
            return {}
        nonce, ciphertext, wrapped_key = _decode_envelope(tenant, block)
        async with self._session.client("kms") as kms:
            try:
                response = await kms.decrypt(
                    CiphertextBlob=wrapped_key,
                    EncryptionContext=encryption_context(tenant),
                )
            except ClientError as exc:
                raise _key_error(exc) from exc
        try:
            plaintext = AESGCM(response["Plaintext"]).decrypt(
                nonce,
                ciphertext,
                associated_data(tenant),
            )
            values = json.loads(plaintext)
        except (InvalidTag, KeyError, TypeError, UnicodeDecodeError, ValueError) as exc:
            raise _malformed(exc) from exc
        if not isinstance(values, dict):
            raise _malformed()
        return {str(key): str(value) for key, value in values.items()}


def _decode_envelope(tenant: str, block: str) -> tuple[bytes, bytes, bytes]:
    try:
        payload: Any = json.loads(block)
    except ValueError as exc:
        raise _malformed(exc) from exc
    if not isinstance(payload, dict):
        raise _malformed()
    if (
        payload.get("v") != ENVELOPE_VERSION
        or payload.get("alg") != ALGORITHM
        or payload.get("tenant") != tenant
    ):
        raise _malformed()
    try:
        return (
            base64.b64decode(str(payload["nonce"])),
            base64.b64decode(str(payload["ciphertext"])),
            base64.b64decode(str(payload["wrappedKey"])),
        )
    except (KeyError, TypeError, ValueError, binascii.Error) as exc:
        raise _malformed(exc) from exc


def _encode(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


def _error_code(exc: ClientError) -> str:
    response: Any = exc.response
    error = response.get("Error", {}) if isinstance(response, dict) else {}
    return str(error.get("Code", ""))


def _key_error(exc: ClientError) -> AppError:
    code = _PERMANENT_KEY_ERRORS.get(_error_code(exc))
    if code is not None:
        return PermanentError(code, "the PII key cannot be used", cause=exc)
    return _key_unavailable(exc)


def _key_unavailable(cause: BaseException | None = None) -> TransientError:
    return TransientError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "the PII key is unavailable",
        cause=cause,
    )


def _malformed(cause: BaseException | None = None) -> PermanentError:
    return PermanentError(
        ErrorCode.VALIDATION_FAILED,
        "the PII block is malformed",
        cause=cause,
    )
