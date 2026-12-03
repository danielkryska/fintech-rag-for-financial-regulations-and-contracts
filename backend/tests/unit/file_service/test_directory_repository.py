"""DirectoryRepository against the Keycloak admin REST API (mocked with respx)."""

from __future__ import annotations

import asyncio

import httpx
import pytest
import respx
from fakes import FakeMonotonic

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.settings import Settings
from rag.file_service.repositories.directory import DirectoryRepository

IDP = "https://idp.test"
TOKEN_PATH = "/realms/master/protocol/openid-connect/token"
USER_PATH = "/admin/realms/rag/users/u-1"
GROUPS_PATH = f"{USER_PATH}/groups"
ROLES_PATH = f"{USER_PATH}/role-mappings/realm"


def _settings(**overrides):
    values = {
        "keycloak_url": IDP,
        "oidc_realm": "rag",
        "keycloak_admin": "admin",
        "keycloak_admin_password": "admin-password",
    }
    values.update(overrides)
    return Settings(**values)


def _run(repository: DirectoryRepository, user_id: str = "u-1"):
    async def call():
        async with httpx.AsyncClient() as client:
            repository._http_client = client
            return await repository.fetch(user_id)

    return asyncio.run(call())


@respx.mock
def test_fetch_reads_groups_and_realm_roles() -> None:
    token_route = respx.post(f"{IDP}{TOKEN_PATH}").mock(
        return_value=httpx.Response(200, json={"access_token": "at", "expires_in": 300})
    )
    user_route = respx.get(f"{IDP}{USER_PATH}").mock(
        return_value=httpx.Response(200, json={"id": "u-1"})
    )
    respx.get(f"{IDP}{GROUPS_PATH}").mock(
        return_value=httpx.Response(
            200,
            json=[
                {"path": "/acme/geneva"},
                {"path": "/acme"},
            ],
        )
    )
    respx.get(f"{IDP}{ROLES_PATH}").mock(
        return_value=httpx.Response(
            200,
            json=[{"name": "user"}, {"name": "records-admin"}],
        )
    )

    user = _run(DirectoryRepository(_settings(), clock=FakeMonotonic()))

    assert user is not None
    assert user.groups == ("/acme", "/acme/geneva")
    assert user.roles == ("records-admin", "user")
    assert token_route.called
    assert user_route.calls[0].request.headers["Authorization"] == "Bearer at"


@respx.mock
def test_admin_token_is_reused_between_calls() -> None:
    token_route = respx.post(f"{IDP}{TOKEN_PATH}").mock(
        return_value=httpx.Response(200, json={"access_token": "at", "expires_in": 300})
    )
    respx.get(f"{IDP}{USER_PATH}").mock(return_value=httpx.Response(200, json={"id": "u-1"}))
    respx.get(f"{IDP}{GROUPS_PATH}").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{IDP}{ROLES_PATH}").mock(return_value=httpx.Response(200, json=[]))
    repository = DirectoryRepository(_settings(), clock=FakeMonotonic())

    _run(repository)
    _run(repository)

    assert token_route.call_count == 1


@respx.mock
def test_unknown_user_returns_none_without_reading_groups() -> None:
    respx.post(f"{IDP}{TOKEN_PATH}").mock(
        return_value=httpx.Response(200, json={"access_token": "at", "expires_in": 300})
    )
    respx.get(f"{IDP}{USER_PATH}").mock(return_value=httpx.Response(404))
    groups_route = respx.get(f"{IDP}{GROUPS_PATH}").mock(return_value=httpx.Response(200, json=[]))

    user = _run(DirectoryRepository(_settings(), clock=FakeMonotonic()))

    assert user is None
    assert not groups_route.called


def test_missing_admin_credentials_fail_closed() -> None:
    repository = DirectoryRepository(
        _settings(keycloak_admin=None, keycloak_admin_password=None),
        clock=FakeMonotonic(),
    )

    with pytest.raises(PermanentError) as caught:
        _run(repository)

    assert caught.value.code == ErrorCode.CONFIGURATION


@respx.mock
def test_directory_server_error_is_transient() -> None:
    respx.post(f"{IDP}{TOKEN_PATH}").mock(
        return_value=httpx.Response(200, json={"access_token": "at", "expires_in": 300})
    )
    respx.get(f"{IDP}{USER_PATH}").mock(return_value=httpx.Response(503))

    with pytest.raises(TransientError):
        _run(DirectoryRepository(_settings(), clock=FakeMonotonic()))


@respx.mock
def test_expired_admin_token_is_refreshed_once() -> None:
    token_route = respx.post(f"{IDP}{TOKEN_PATH}").mock(
        return_value=httpx.Response(200, json={"access_token": "at", "expires_in": 300})
    )
    respx.get(f"{IDP}{USER_PATH}").mock(
        side_effect=[
            httpx.Response(401),
            httpx.Response(200, json={"id": "u-1"}),
        ]
    )
    respx.get(f"{IDP}{GROUPS_PATH}").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{IDP}{ROLES_PATH}").mock(return_value=httpx.Response(200, json=[]))

    user = _run(DirectoryRepository(_settings(), clock=FakeMonotonic()))

    assert user is not None
    assert token_route.call_count == 2
