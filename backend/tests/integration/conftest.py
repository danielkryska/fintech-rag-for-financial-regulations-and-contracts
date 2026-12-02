"""Fixtures for the live local-stack integration suite.

Marked ``integration`` and excluded from CI (``pytest -m "not integration"``).
They need ``make up`` and the step-9 Terraform apply, plus ``local/.env.local``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from local_stack import Stack, build_stack, stack_unavailable_reason

from rag.file_service.models import DocumentRecord


@pytest.fixture(scope="session")
def stack() -> Stack:
    """Return the live stack handle, or skip with the missing dependency named."""
    handle = build_stack()
    reason = stack_unavailable_reason(
        handle.api_base,
        handle.keycloak_url,
        handle.realm,
        handle.settings.opensearch_url or "",
    )
    if reason is not None:
        pytest.skip(f"local stack not available: {reason}")
    missing = [user for user, password in handle.passwords.items() if not password]
    if missing:
        pytest.skip(
            "local/.env.local has no password for "
            + ", ".join(sorted(missing))
            + "; run 'make bootstrap'"
        )
    return handle


@pytest.fixture
def seeded_documents(stack: Stack) -> Iterator[Callable[..., DocumentRecord]]:
    """Seed fixtures and archive them again after the test."""
    created: list[DocumentRecord] = []

    def seed(**kwargs: Any) -> DocumentRecord:
        record = stack.seed_document(**kwargs)
        created.append(record)
        return record

    yield seed

    for record in created:
        stack.archive_seed(record)
