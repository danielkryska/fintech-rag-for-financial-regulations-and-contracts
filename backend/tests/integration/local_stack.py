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
from botocore.exceptions import ClientError

from rag.commons.aws import AwsSessionFactory
from rag.commons.settings import Settings
from rag.contracts.dtos import DocumentStatus
from rag.file_service.models import DocumentRecord
from rag.file_service.repositories.documents import DocumentsRepository
from rag.file_service.repositories.file_index import FileIndexRepository

REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_FILE = REPO_ROOT / "local" / ".env.local"

DEFAULT_API_BASE = "http://localhost:4566/restapis/c50710dd/local/_user_request_"
DEFAULT_KEYCLOAK_URL = "http://localhost:8080"
DEFAULT_OPENSEARCH_URL = "http://localhost:9200"
DEFAULT_AWS_ENDPOINT = "http://localhost:4566"
DEFAULT_DOCUMENTS_TABLE = "rag-documents-local"
DEFAULT_RAW_DOCS_BUCKET = "rag-raw-docs-local"
DEFAULT_AUDIT_BUCKET = "rag-audit-local"
DEFAULT_FILE_INDEX = "rag-files"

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
SYNTHETIC_PDF = b"%PDF-1.4\n% synthetic local integration fixture\n%%EOF\n"


def sha256_hex(data: bytes) -> str:
    """Return the lowercase hex SHA-256 of ``data``."""
    return hashlib.sha256(data).hexdigest()


def load_env_file(path: Path = ENV_FILE) -> dict[str, str]:
    """Parse a simple ``KEY=VALUE`` file; missing files yield an empty map."""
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
    """One handle on the running local stack."""

    api_base: str
    keycloak_url: str
    realm: str
    passwords: dict[str, str]
    settings: Settings
    aws: AwsSessionFactory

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
        """Call the API Gateway proxy, minting a fresh token per request."""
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

    def seed_document(
        self,
        *,
        filename: str,
        acl_groups: tuple[str, ...],
        tenant: str = "acme",
        doc_class: str = "general",
        status: DocumentStatus = DocumentStatus.REGISTERED,
    ) -> DocumentRecord:
        """Write a metadata and index fixture straight to the local stores.

        The API cannot create a Zurich-ACL document: the only records-admin user
        is in Geneva. Seeding exercises the API's directory-driven ACL filter for
        a document that a different entitled user owns.
        """
        doc_id = str(uuid4())
        record = DocumentRecord(
            doc_id=doc_id,
            version=1,
            filename=filename,
            size_bytes=len(SYNTHETIC_PDF),
            sha256=sha256_hex(SYNTHETIC_PDF),
            mime="application/pdf",
            acl_groups=acl_groups,
            doc_class=doc_class,
            tenant=tenant,
            status=status,
            updated_at=datetime.now(UTC),
            uploader_id="local-integration-seed",
            object_key=f"raw/{tenant}/{doc_id}/1/{filename}",
        )
        asyncio.run(self._write_seed(record))
        return record

    async def _write_seed(self, record: DocumentRecord) -> None:
        await DocumentsRepository(self.aws, self.settings.documents_table).put(record)
        await FileIndexRepository(self.settings).index_document(record)

    def archive_seed(self, record: DocumentRecord) -> None:
        """Archive a seeded fixture so it leaves the default list and search."""
        now = datetime.now(UTC)

        async def run() -> None:
            repository = DocumentsRepository(self.aws, self.settings.documents_table)
            if await repository.mark_archived(record, archived_at=now):
                archived = replace(record, archived=True, archived_at=now, updated_at=now)
                await FileIndexRepository(self.settings).index_document(archived)

        asyncio.run(run())

    def audit_exists(self, key: str) -> bool:
        """Whether the WORM audit object exists with the exact key."""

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

    def wait_for_document(
        self,
        doc_id: str,
        user: str,
        status: str,
        *,
        timeout: float = DOCUMENT_TIMEOUT,
    ) -> dict[str, Any]:
        """Poll the detail route until ``status`` appears or the deadline passes."""
        deadline = time.monotonic() + timeout
        last: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            response = self.request("GET", f"/documents/{doc_id}", user=user)
            if response.status_code == 200:
                last = response.json()
                if last.get("status") == status:
                    return last
            time.sleep(POLL_SECONDS)
        raise AssertionError(f"document {doc_id} did not reach {status}; last={last}")

    def search_ids(self, user: str, query: str) -> set[str]:
        """Return the document ids the name search returns for ``user``."""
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
        """Wait for the index to include (or stop including) ``doc_id``."""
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
    """Probe each dependency once; return a human-readable reason or ``None``."""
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
    """Read the local configuration and return a stack handle."""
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
        file_index_name=env("RAG_FILE_INDEX", DEFAULT_FILE_INDEX),
    )
    return Stack(
        api_base=env("RAG_API_BASE_URL", DEFAULT_API_BASE).rstrip("/"),
        keycloak_url=env("KEYCLOAK_URL", DEFAULT_KEYCLOAK_URL).rstrip("/"),
        realm=env("OIDC_REALM", "rag"),
        passwords={user: env(env_name, "") for user, env_name in PASSWORD_ENV.items()},
        settings=settings,
        aws=AwsSessionFactory(settings),
    )
