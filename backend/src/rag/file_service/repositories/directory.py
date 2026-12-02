"""Directory repository: resolve a caller's groups and roles at query time.

The file service never trusts ``groups``/``roles`` from the signed token. It
reads them from the identity provider's administrative directory (ADR-0011,
FR-04). The local stack uses Keycloak's admin REST API; a deployed environment
reaches the same API over the private IdP path recorded in the Level 3 drawing.

Only ids, group paths, and role names travel; no user attributes are read or
logged.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.settings import Settings

_HTTP_UNAUTHORIZED = 401
_HTTP_FORBIDDEN = 403
_HTTP_NOT_FOUND = 404
_HTTP_SERVER_ERROR = 500
_HTTP_TIMEOUT_SECONDS = 5.0
_ADMIN_CLIENT_ID = "admin-cli"
_TOKEN_SAFETY_SECONDS = 30


@dataclass(frozen=True, slots=True)
class DirectoryUser:
    """The entitlement-relevant directory record for one caller."""

    user_id: str
    groups: tuple[str, ...]
    roles: tuple[str, ...]


class DirectoryRepository:
    """Reads groups and realm roles from the identity provider's directory."""

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.AsyncClient | None = None,
        clock: Callable[[], float] = time.monotonic,
        timeout_seconds: float = _HTTP_TIMEOUT_SECONDS,
    ) -> None:
        self._settings = settings
        self._http_client = http_client
        self._clock = clock
        self._timeout_seconds = timeout_seconds
        self._admin_token: str | None = None
        self._admin_token_expires_at = 0.0

    async def fetch(self, user_id: str) -> DirectoryUser | None:
        """Return the caller's directory record, or ``None`` when absent."""
        if not user_id:
            return None
        if self._http_client is not None:
            return await self._fetch_with(self._http_client, user_id)
        async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
            return await self._fetch_with(client, user_id)

    async def _fetch_with(
        self,
        client: httpx.AsyncClient,
        user_id: str,
    ) -> DirectoryUser | None:
        token = await self._admin_token_for(client)
        base = self._admin_base()
        encoded = quote(user_id, safe="")
        user_response = await self._get(
            client,
            f"{base}/users/{encoded}",
            token,
            allow_unauthorized_retry=True,
        )
        if user_response is None:
            return None
        groups_response = await self._get(client, f"{base}/users/{encoded}/groups", token)
        roles_response = await self._get(
            client,
            f"{base}/users/{encoded}/role-mappings/realm",
            token,
        )
        groups = _group_paths(_json_list(groups_response))
        roles = _role_names(_json_list(roles_response))
        return DirectoryUser(user_id=user_id, groups=groups, roles=roles)

    async def _get(
        self,
        client: httpx.AsyncClient,
        url: str,
        token: str,
        *,
        allow_unauthorized_retry: bool = False,
    ) -> httpx.Response | None:
        try:
            response = await client.get(url, headers={"Authorization": f"Bearer {token}"})
            if response.status_code == _HTTP_UNAUTHORIZED and allow_unauthorized_retry:
                self._admin_token = None
                token = await self._admin_token_for(client)
                response = await client.get(
                    url,
                    headers={"Authorization": f"Bearer {token}"},
                )
        except httpx.HTTPError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the directory is unavailable",
                cause=exc,
            ) from exc
        if response.status_code == _HTTP_NOT_FOUND:
            return None
        if response.status_code >= _HTTP_SERVER_ERROR:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the directory is unavailable",
            )
        if response.status_code >= _HTTP_FORBIDDEN:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the directory rejected the service identity",
            )
        return response

    async def _admin_token_for(self, client: httpx.AsyncClient) -> str:
        now = self._clock()
        if self._admin_token is not None and now < self._admin_token_expires_at:
            return self._admin_token
        username = self._settings.keycloak_admin
        password = self._settings.keycloak_admin_password
        if not username or password is None:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "directory admin credentials are not configured",
            )
        form = {
            "grant_type": "password",
            "client_id": _ADMIN_CLIENT_ID,
            "username": username,
            "password": password.get_secret_value(),
        }
        try:
            response = await client.post(self._admin_token_url(), data=form)
        except httpx.HTTPError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the directory token endpoint is unavailable",
                cause=exc,
            ) from exc
        if response.status_code >= _HTTP_SERVER_ERROR:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the directory token endpoint is unavailable",
            )
        if response.status_code >= _HTTP_UNAUTHORIZED:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "the directory rejected the service identity",
            )
        payload: Any = response.json()
        token = payload.get("access_token") if isinstance(payload, dict) else None
        if not isinstance(token, str) or not token:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "the directory token response is malformed",
            )
        expires_in = payload.get("expires_in", 60) if isinstance(payload, dict) else 60
        lifetime = int(expires_in) if isinstance(expires_in, (int, float, str)) else 60
        self._admin_token = token
        self._admin_token_expires_at = now + max(lifetime - _TOKEN_SAFETY_SECONDS, 1)
        return token

    def _admin_base(self) -> str:
        base = self._settings.keycloak_url.rstrip("/")
        return f"{base}/admin/realms/{self._settings.oidc_realm}"

    def _admin_token_url(self) -> str:
        base = self._settings.keycloak_url.rstrip("/")
        return f"{base}/realms/master/protocol/openid-connect/token"


def _json_list(response: httpx.Response | None) -> list[dict[str, Any]]:
    if response is None:
        return []
    try:
        payload: Any = response.json()
    except ValueError as exc:
        raise TransientError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "the directory response is malformed",
            cause=exc,
        ) from exc
    if not isinstance(payload, list):
        raise TransientError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "the directory response is malformed",
        )
    return [item for item in payload if isinstance(item, dict)]


def _group_paths(items: list[dict[str, Any]]) -> tuple[str, ...]:
    paths: list[str] = []
    for item in items:
        path = item.get("path")
        if isinstance(path, str) and path:
            paths.append(path)
    return tuple(sorted(set(paths)))


def _role_names(items: list[dict[str, Any]]) -> tuple[str, ...]:
    names: list[str] = []
    for item in items:
        name = item.get("name")
        if isinstance(name, str) and name:
            names.append(name)
    return tuple(sorted(set(names)))
