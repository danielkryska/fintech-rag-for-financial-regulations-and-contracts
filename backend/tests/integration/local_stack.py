"""Helpers for the live local-stack integration tests.

These run only with the ``integration`` marker and a running local stack
(MiniStack, Keycloak, OpenSearch) after ``make tf-apply``. Values come from the
environment first and then ``local/.env.local``, which ``make bootstrap`` writes.
No secret is printed; only ids, filenames, and status codes are asserted.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from boto3.dynamodb.types import Binary, TypeDeserializer
from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.settings import Settings
from rag.contracts.dtos import DocumentStatus, ProcessingStep
from rag.file_service.models import DocumentRecord, ProcessingRecord
from rag.file_service.repositories.documents import DocumentsRepository
from rag.file_service.repositories.file_index import FileIndexRepository
from rag.file_service.repositories.processing import ProcessingRepository
from rag.pii_worker.repositories.registry_store import DynamoEntityRegistryRepository

REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_FILE = REPO_ROOT / "local" / ".env.local"

DEFAULT_API_BASE = "http://localhost:4566/restapis/c50710dd/local/_user_request_"
DEFAULT_KEYCLOAK_URL = "http://localhost:8080"
DEFAULT_OPENSEARCH_URL = "http://localhost:9200"
DEFAULT_AWS_ENDPOINT = "http://localhost:4566"
DEFAULT_DOCUMENTS_TABLE = "rag-documents-local"
DEFAULT_RAW_DOCS_BUCKET = "rag-raw-docs-local"
DEFAULT_AUDIT_BUCKET = "rag-audit-local"
DEFAULT_TEMP_META_TABLE = "rag-temp-meta-local"
DEFAULT_PROCESSED_BUCKET = "rag-processed-local"
DEFAULT_QUARANTINE_BUCKET = "rag-quarantine-local"
DEFAULT_FILE_INDEX = "rag-files"
DEFAULT_PII_MAP_TABLE = "rag-pii-map-local"
DEFAULT_PII_KEY_ALIAS = "alias/rag-pii-map-local"
DEFAULT_PII_LOG_GROUP = "/aws/lambda/rag-pii-worker-local"
DEFAULT_PII_ECS_LOG_GROUP = "/aws/ecs/rag-pii-worker-local"
DEFAULT_CHUNKS_TABLE = "rag-chunks-local"
DEFAULT_CHUNKS_INDEX_ALIAS = "rag-chunks"
DEFAULT_CHUNKS_INDEX_WRITE_ALIAS = "rag-chunks-write"
DEFAULT_CHUNKS_INDEX_VERSION = 1
DEFAULT_EMBEDDING_LOG_GROUP = "/aws/lambda/rag-embedding-worker-local"
DEFAULT_COORDINATOR_LOG_GROUP = "/aws/lambda/rag-indexing-coordinator-local"
DEFAULT_INDEX_WRITER_LOG_GROUP = "/aws/lambda/rag-index-writer-local"

TOKEN_CLIENT_ID = "rag-eval-user"
API_TIMEOUT = 30.0
PROBE_TIMEOUT = 5.0
DOCUMENT_TIMEOUT = 90.0
SEARCH_TIMEOUT = 20.0
POLL_SECONDS = 1.0

PASSWORD_ENV = {
    "alice": "RAG_ALICE_PASSWORD",
    "bob": "RAG_BOB_PASSWORD",
    "rita": "RAG_RITA_PASSWORD",
}
MANUAL_FIXTURE_DIR = REPO_ROOT / "backend" / "tests" / "fixtures" / "manual" / "pdfs"
# A parseable PDF is required: a hand-written ``%PDF-`` stub is quarantined as
# unreadable at extraction.
SYNTHETIC_PDF = (MANUAL_FIXTURE_DIR / "m6-pii-synthetic.pdf").read_bytes()


_DESERIALIZER = TypeDeserializer()


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _deserialize(item: dict[str, Any]) -> dict[str, Any]:
    return {name: _DESERIALIZER.deserialize(value) for name, value in item.items()}


def load_env_file(path: Path = ENV_FILE) -> dict[str, str]:
    if not path.exists():
        return {}
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


@dataclass
class Stack:
    api_base: str
    keycloak_url: str
    realm: str
    passwords: dict[str, str]
    settings: Settings
    aws: AwsSessionFactory
    pii_log_group: str
    pii_ecs_log_group: str
    embedding_log_group: str
    coordinator_log_group: str
    index_writer_log_group: str

    def token(self, user: str) -> str:
        """Mint a fresh password-grant token.

        A fresh token per request also works around MiniStack's authorizer result
        cache, which is keyed by token only: a cached allow policy scoped to one
        route is rejected on a different route. Real API Gateway keys the cache
        per method ARN; the emulator does not.
        """
        password = self.passwords.get(user)
        if not password:
            raise LookupError(f"no local password for {user}")
        response = httpx.post(
            f"{self.keycloak_url}/realms/{self.realm}/protocol/openid-connect/token",
            data={
                "client_id": TOKEN_CLIENT_ID,
                "username": user,
                "password": password,
                "grant_type": "password",
            },
            timeout=API_TIMEOUT,
        )
        response.raise_for_status()
        access_token = response.json().get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise AssertionError("the token endpoint returned no access token")
        return access_token

    def request(  # noqa: PLR0913 - one HTTP call's transport fields
        self,
        method: str,
        path: str,
        *,
        user: str | None = None,
        token: str | None = None,
        json: Any = None,
        params: dict[str, str] | None = None,
    ) -> httpx.Response:
        headers: dict[str, str] = {}
        bearer = token if token is not None else (self.token(user) if user else None)
        if bearer:
            headers["Authorization"] = f"Bearer {bearer}"
        return httpx.request(
            method,
            f"{self.api_base}{path}",
            headers=headers,
            json=json,
            params=params,
            timeout=API_TIMEOUT,
        )

    def seed_document(  # noqa: PLR0913 - one fixture record's fields
        self,
        *,
        filename: str,
        acl_groups: tuple[str, ...],
        tenant: str = "acme",
        doc_class: str = "general",
        status: DocumentStatus = DocumentStatus.REGISTERED,
        object_key: str | None = None,
        size_bytes: int | None = None,
        sha256: str | None = None,
        reason_code: str | None = None,
        current_step: ProcessingStep | None = None,
        attempts: int = 0,
        started_at: datetime | None = None,
    ) -> DocumentRecord:
        """Write a metadata and index fixture straight to the local stores.

        The API cannot create a Zurich-ACL document: the only records-admin user
        is in Geneva. Seeding exercises the API's directory-driven ACL filter for
        a document that a different entitled user owns. An ``object_key``
        override points a retry fixture at an already-uploaded raw object.
        """
        doc_id = str(uuid4())
        record = DocumentRecord(
            doc_id=doc_id,
            version=1,
            filename=filename,
            size_bytes=len(SYNTHETIC_PDF) if size_bytes is None else size_bytes,
            sha256=sha256_hex(SYNTHETIC_PDF) if sha256 is None else sha256,
            mime="application/pdf",
            acl_groups=acl_groups,
            doc_class=doc_class,
            tenant=tenant,
            status=status,
            updated_at=datetime.now(UTC),
            uploader_id="local-integration-seed",
            object_key=object_key or f"raw/{tenant}/{doc_id}/1/{filename}",
            reason_code=reason_code,
            current_step=current_step,
            attempts=attempts,
            started_at=started_at,
        )
        asyncio.run(self._write_seed(record))
        return record

    def seed_processing_record(self, record: ProcessingRecord, *, ttl_days: int = 1) -> None:
        """Write a ``rag-temp-meta`` fixture, e.g. a quarantined version to retry."""
        repository = ProcessingRepository(
            self.aws,
            self.settings.temp_meta_table,
            ttl_days=ttl_days,
        )
        item = repository.to_item(record)

        async def run() -> None:
            async with self.aws.client("dynamodb") as client:
                await client.put_item(
                    TableName=self.settings.temp_meta_table,
                    Item=item,
                )

        asyncio.run(run())

    async def _write_seed(self, record: DocumentRecord) -> None:
        await DocumentsRepository(self.aws, self.settings.documents_table).put(record)
        await FileIndexRepository(self.settings).index_document(record)

    def archive_seed(self, record: DocumentRecord) -> None:
        now = datetime.now(UTC)

        async def run() -> None:
            repository = DocumentsRepository(self.aws, self.settings.documents_table)
            if await repository.mark_archived(record, archived_at=now):
                archived = replace(record, archived=True, archived_at=now, updated_at=now)
                await FileIndexRepository(self.settings).index_document(archived)

        asyncio.run(run())

    def audit_exists(self, key: str) -> bool:

        async def head() -> bool:
            try:
                async with self.aws.client("s3") as client:
                    await client.head_object(
                        Bucket=self.settings.audit_bucket,
                        Key=key,
                    )
            except ClientError as exc:
                code = str(exc.response.get("Error", {}).get("Code", ""))
                if code in {"404", "NoSuchKey", "NotFound"}:
                    return False
                raise
            return True

        return asyncio.run(head())

    def read_object(self, bucket: str, key: str) -> bytes:

        async def read() -> bytes:
            async with self.aws.client("s3") as client:
                response = await client.get_object(Bucket=bucket, Key=key)
                body = response["Body"]
                try:
                    data: bytes = await body.read()
                finally:
                    body.close()
            return data

        return asyncio.run(read())

    def processing_record(self, doc_id: str, version: int = 1) -> ProcessingRecord | None:
        repository = ProcessingRepository(
            self.aws,
            self.settings.temp_meta_table,
            ttl_days=1,
        )
        return asyncio.run(repository.get(doc_id, version))

    def document_item(self, doc_id: str, version: int = 1) -> dict[str, Any] | None:
        async def get() -> dict[str, Any] | None:
            async with self.aws.client("dynamodb") as client:
                response = await client.get_item(
                    TableName=self.settings.documents_table,
                    Key={"PK": {"S": doc_id}, "SK": {"S": f"v{version}"}},
                    ConsistentRead=True,
                )
            item = response.get("Item")
            return _deserialize(item) if item else None

        return asyncio.run(get())

    def wait_for_indexed(
        self,
        doc_id: str,
        version: int = 1,
        *,
        timeout: float = DOCUMENT_TIMEOUT,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        last: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            last = self.document_item(doc_id, version)
            if last is not None:
                status = last.get("status")
                if status == "INDEXED":
                    return last
                if status == "QUARANTINED":
                    break
            time.sleep(POLL_SECONDS)
        raise AssertionError(
            f"document {doc_id} v{version} did not reach INDEXED within {timeout:.0f}s; "
            f"last={None if last is None else last.get('status')}"
        )

    def chunk_items(self, doc_id: str, version: int = 1) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []

        async def query() -> None:
            kwargs: dict[str, Any] = {
                "TableName": self.settings.chunks_table,
                "IndexName": "GSI1",
                "KeyConditionExpression": "GSI1PK = :pk",
                "ExpressionAttributeValues": {":pk": {"S": f"D#{doc_id}#{version}"}},
            }
            while True:
                async with self.aws.client("dynamodb") as client:
                    response = await client.query(**kwargs)
                items.extend(_deserialize(item) for item in response.get("Items", []))
                last = response.get("LastEvaluatedKey")
                if not last:
                    return
                kwargs["ExclusiveStartKey"] = last

        asyncio.run(query())
        return items

    def cache_item(self, embedding_model: str, content_hash: str) -> dict[str, Any] | None:
        async def get() -> dict[str, Any] | None:
            async with self.aws.client("dynamodb") as client:
                response = await client.get_item(
                    TableName=self.settings.chunks_table,
                    Key={"PK": {"S": f"EMB#{embedding_model}#{content_hash}"}},
                    ConsistentRead=True,
                )
            item = response.get("Item")
            if not item:
                return None
            row = _deserialize(item)
            binary = row.get("vector")
            row["vector"] = binary.value if isinstance(binary, Binary) else binary
            return row

        return asyncio.run(get())

    def opensearch_request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
    ) -> httpx.Response:
        base = (self.settings.opensearch_url or "").rstrip("/")
        if not base:
            raise AssertionError("OPENSEARCH_URL is not configured")
        return httpx.request(method, f"{base}{path}", json=json, timeout=API_TIMEOUT)

    def scan_pii_items(self) -> list[dict[str, Any]]:

        async def scan() -> list[dict[str, Any]]:
            items: list[dict[str, Any]] = []
            async with self.aws.client("dynamodb") as client:
                response = await client.scan(TableName=self.settings.pii_map_table)
                items.extend(response.get("Items", []))
                while response.get("LastEvaluatedKey"):
                    response = await client.scan(
                        TableName=self.settings.pii_map_table,
                        ExclusiveStartKey=response["LastEvaluatedKey"],
                    )
                    items.extend(response.get("Items", []))
            return items

        return asyncio.run(scan())

    def pii_registry(self) -> DynamoEntityRegistryRepository:
        return DynamoEntityRegistryRepository(
            self.aws,
            table_name=self.settings.pii_map_table,
            key_alias=self.settings.pii_key_alias,
        )

    def clear_pii_registry(self) -> None:
        """Reset the local PII map so a run starts without stale entities."""

        async def clear() -> None:
            async with self.aws.client("dynamodb") as client:
                response = await client.scan(TableName=self.settings.pii_map_table)
                items = list(response.get("Items", []))
                while response.get("LastEvaluatedKey"):
                    response = await client.scan(
                        TableName=self.settings.pii_map_table,
                        ExclusiveStartKey=response["LastEvaluatedKey"],
                    )
                    items.extend(response.get("Items", []))
                for item in items:
                    await client.delete_item(
                        TableName=self.settings.pii_map_table,
                        Key={"PK": item["PK"], "SK": item["SK"]},
                    )

        asyncio.run(clear())

    def log_events(self, log_group: str, *, start_ms: int) -> list[dict[str, Any]]:

        async def read() -> list[dict[str, Any]]:
            events: list[dict[str, Any]] = []
            async with self.aws.client("logs") as client:
                response = await client.filter_log_events(
                    logGroupName=log_group,
                    startTime=start_ms,
                    limit=1000,
                )
                events.extend(response.get("events", []))
                while response.get("nextToken"):
                    response = await client.filter_log_events(
                        logGroupName=log_group,
                        startTime=start_ms,
                        limit=1000,
                        nextToken=response["nextToken"],
                    )
                    events.extend(response.get("events", []))
            return [event for event in events if int(event.get("timestamp", 0)) >= start_ms]

        return asyncio.run(read())

    def wait_for_document(
        self,
        doc_id: str,
        user: str,
        status: str,
        *,
        timeout: float = DOCUMENT_TIMEOUT,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        last: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            response = self.request("GET", f"/documents/{doc_id}", user=user)
            if response.status_code == 200:
                last = response.json()
                if last.get("status") == status:
                    return last
            time.sleep(POLL_SECONDS)
        raise AssertionError(
            f"document {doc_id} did not reach {status} within {timeout:.0f}s; last={last}"
        )

    def wait_for_document_in(
        self,
        doc_id: str,
        user: str,
        statuses: frozenset[str],
        *,
        timeout: float = DOCUMENT_TIMEOUT,
    ) -> dict[str, Any]:
        """Wait for any state in a set; registration is transient once C2 runs."""
        deadline = time.monotonic() + timeout
        last: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            response = self.request("GET", f"/documents/{doc_id}", user=user)
            if response.status_code == 200:
                last = response.json()
                if last.get("status") in statuses:
                    return last
            time.sleep(POLL_SECONDS)
        expected = ", ".join(sorted(statuses))
        raise AssertionError(
            f"document {doc_id} did not reach one of [{expected}] "
            f"within {timeout:.0f}s; last={last}"
        )

    def search_ids(self, user: str, query: str) -> set[str]:
        response = self.request("GET", "/documents", user=user, params={"q": query})
        assert response.status_code == 200, response.text
        return {item["docId"] for item in response.json()["items"]}

    def wait_for_search(
        self,
        user: str,
        query: str,
        doc_id: str,
        *,
        present: bool = True,
        timeout: float = SEARCH_TIMEOUT,
    ) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if (doc_id in self.search_ids(user, query)) is present:
                return
            time.sleep(POLL_SECONDS)
        state = "appear in" if present else "leave"
        raise AssertionError(f"document {doc_id} did not {state} the search for {query}")


def stack_unavailable_reason(
    api_base: str,
    keycloak_url: str,
    realm: str,
    opensearch_url: str,
) -> str | None:
    checks = (
        ("MiniStack API", f"{api_base}/health"),
        ("Keycloak", f"{keycloak_url}/realms/{realm}/.well-known/openid-configuration"),
        ("OpenSearch", opensearch_url),
    )
    for name, url in checks:
        try:
            response = httpx.get(url, timeout=PROBE_TIMEOUT)
        except httpx.HTTPError as exc:
            return f"{name} is unreachable at {url} ({exc.__class__.__name__})"
        if response.status_code >= 500:
            return f"{name} at {url} returned HTTP {response.status_code}"
    return None


def build_stack() -> Stack:
    file_env = load_env_file()

    def env(name: str, default: str) -> str:
        return os.environ.get(name) or file_env.get(name) or default

    settings = Settings(
        aws_endpoint_url=env("AWS_ENDPOINT_URL", DEFAULT_AWS_ENDPOINT),
        aws_access_key_id=env("AWS_ACCESS_KEY_ID", "test"),
        aws_secret_access_key=env("AWS_SECRET_ACCESS_KEY", "test"),
        aws_region=env("AWS_REGION", "eu-central-1"),
        s3_addressing_style="path",
        opensearch_url=env("OPENSEARCH_URL", DEFAULT_OPENSEARCH_URL),
        documents_table=env("RAG_DOCUMENTS_TABLE", DEFAULT_DOCUMENTS_TABLE),
        raw_docs_bucket=env("RAG_RAW_DOCS_BUCKET", DEFAULT_RAW_DOCS_BUCKET),
        audit_bucket=env("RAG_AUDIT_BUCKET", DEFAULT_AUDIT_BUCKET),
        temp_meta_table=env("RAG_TEMP_META_TABLE", DEFAULT_TEMP_META_TABLE),
        processed_bucket=env("RAG_PROCESSED_BUCKET", DEFAULT_PROCESSED_BUCKET),
        quarantine_bucket=env("RAG_QUARANTINE_BUCKET", DEFAULT_QUARANTINE_BUCKET),
        file_index_name=env("RAG_FILE_INDEX", DEFAULT_FILE_INDEX),
        pii_map_table=env("RAG_PII_MAP_TABLE", DEFAULT_PII_MAP_TABLE),
        pii_key_alias=env("RAG_PII_KEY_ALIAS", DEFAULT_PII_KEY_ALIAS),
        chunks_table=env("RAG_CHUNKS_TABLE", DEFAULT_CHUNKS_TABLE),
        chunks_index_alias=env("RAG_CHUNKS_INDEX_ALIAS", DEFAULT_CHUNKS_INDEX_ALIAS),
        chunks_index_write_alias=env(
            "RAG_CHUNKS_INDEX_WRITE_ALIAS", DEFAULT_CHUNKS_INDEX_WRITE_ALIAS
        ),
        chunks_index_version=int(
            env("RAG_CHUNKS_INDEX_VERSION", str(DEFAULT_CHUNKS_INDEX_VERSION))
        ),
    )
    aws = AwsSessionFactory(settings)
    configured_api_base = os.environ.get("RAG_API_BASE_URL") or file_env.get("RAG_API_BASE_URL")
    api_base = (
        configured_api_base.rstrip("/")
        if configured_api_base
        else _discover_api_base(settings, aws)
    )
    return Stack(
        api_base=api_base,
        keycloak_url=env("KEYCLOAK_URL", DEFAULT_KEYCLOAK_URL).rstrip("/"),
        realm=env("OIDC_REALM", "rag"),
        passwords={user: env(env_name, "") for user, env_name in PASSWORD_ENV.items()},
        settings=settings,
        aws=aws,
        pii_log_group=env("RAG_PII_LOG_GROUP", DEFAULT_PII_LOG_GROUP),
        pii_ecs_log_group=env("RAG_PII_ECS_LOG_GROUP", DEFAULT_PII_ECS_LOG_GROUP),
        embedding_log_group=env("RAG_EMBEDDING_LOG_GROUP", DEFAULT_EMBEDDING_LOG_GROUP),
        coordinator_log_group=env("RAG_COORDINATOR_LOG_GROUP", DEFAULT_COORDINATOR_LOG_GROUP),
        index_writer_log_group=env("RAG_INDEX_WRITER_LOG_GROUP", DEFAULT_INDEX_WRITER_LOG_GROUP),
    )


def _discover_api_base(settings: Settings, aws: AwsSessionFactory) -> str:
    """Find the applied REST API in the emulator so a re-apply's new id just works."""

    async def run() -> str | None:
        async with aws.client("apigateway") as client:
            response = await client.get_rest_apis()
        for api in response.get("items", []):
            if api.get("name") == "rag-api-local":
                endpoint = (settings.aws_endpoint_url or DEFAULT_AWS_ENDPOINT).rstrip("/")
                return f"{endpoint}/restapis/{api['id']}/local/_user_request_"
        return None

    try:
        return asyncio.run(run()) or DEFAULT_API_BASE
    except Exception:
        return DEFAULT_API_BASE
