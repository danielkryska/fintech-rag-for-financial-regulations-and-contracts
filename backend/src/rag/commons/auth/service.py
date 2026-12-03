"""Token verification and exchange for every worker.

Verification is RS256 only and checks ``iss``, ``aud``, ``exp``, ``nbf``, and
``azp``. Keycloak's JWKS is cached for ``OIDC_JWKS_CACHE_SECONDS`` (600 s by
default). Any verification failure is a permanent ``INVALID_TOKEN``; the token
value is never part of an error or a log line.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any, Protocol, cast

import httpx
import jwt
from jwt import PyJWKClient

from rag.commons.auth.models import Claims
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.settings import Settings

RS256 = "RS256"
TOKEN_EXCHANGE_GRANT = "urn:ietf:params:oauth:grant-type:token-exchange"  # noqa: S105
CLIENT_CREDENTIALS_GRANT = "client_credentials"
ACCESS_TOKEN_TYPE = "urn:ietf:params:oauth:token-type:access_token"  # noqa: S105

_HTTP_BAD_REQUEST = 400
_HTTP_SERVER_ERROR = 500


class SigningKey(Protocol):
    """The subset of ``jwt.PyJWK`` the verifier reads."""

    key: Any


class JwksClient(Protocol):
    """The subset of ``jwt.PyJWKClient`` the verifier uses."""

    def get_signing_key_from_jwt(self, token: str) -> SigningKey:
        """Return the signing key for the token's ``kid``."""
        ...


class AuthService:
    """Verifies JWTs and obtains exchanged or service tokens."""

    def __init__(
        self,
        settings: Settings,
        *,
        jwks_client: JwksClient | None = None,
        http_client: httpx.AsyncClient | None = None,
        timeout_seconds: float = 5.0,
    ) -> None:
        self._settings = settings
        self._jwks_client: JwksClient = (
            jwks_client
            if jwks_client is not None
            else cast(
                JwksClient,
                PyJWKClient(
                    settings.jwks_url,
                    cache_keys=True,
                    lifespan=settings.oidc_jwks_cache_seconds,
                ),
            )
        )
        self._http_client = http_client
        self._timeout_seconds = timeout_seconds

    def verify(
        self,
        token: str,
        *,
        audience: str | None = None,
        require_azp: bool = True,
    ) -> Claims:
        """Verify a token and return its claims; raise ``INVALID_TOKEN`` on failure."""
        expected_audience = audience or self._settings.oidc_audience
        if not expected_audience:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "auth audience is not configured",
            )

        required = ["exp", "nbf"]
        if require_azp:
            required.append("azp")
        try:
            signing_key = self._jwks_client.get_signing_key_from_jwt(token)
            payload: dict[str, Any] = jwt.decode(
                token,
                signing_key.key,
                algorithms=[RS256],
                audience=expected_audience,
                issuer=self._settings.oidc_issuer,
                leeway=self._settings.oidc_clock_skew_seconds,
                options={"require": required},
            )
        except jwt.PyJWTError as exc:
            raise PermanentError(
                ErrorCode.INVALID_TOKEN,
                "token verification failed",
                cause=exc,
            ) from exc
        except Exception as exc:  # JWKS fetch or key decoding failed
            raise PermanentError(
                ErrorCode.INVALID_TOKEN,
                "token verification failed",
                cause=exc,
            ) from exc

        azp = payload.get("azp")
        if require_azp and (not isinstance(azp, str) or not azp.strip()):
            raise PermanentError(
                ErrorCode.INVALID_TOKEN,
                "token verification failed",
            )
        allowlist = self._settings.oidc_azp_allowlist
        if isinstance(azp, str) and allowlist and azp not in allowlist:
            raise PermanentError(
                ErrorCode.INVALID_TOKEN,
                "token verification failed",
            )

        try:
            return Claims.model_validate(payload)
        except ValueError as exc:
            raise PermanentError(
                ErrorCode.INVALID_TOKEN,
                "token verification failed",
                cause=exc,
            ) from exc

    async def verify_async(
        self,
        token: str,
        *,
        audience: str | None = None,
        require_azp: bool = True,
    ) -> Claims:
        """Verify a token without blocking the event loop on the JWKS fetch."""
        return await asyncio.to_thread(
            self.verify,
            token,
            audience=audience,
            require_azp=require_azp,
        )

    async def exchange_token(
        self,
        subject_token: str,
        *,
        audience: str,
        scope: str | None = None,
    ) -> str:
        """Exchange the caller's token for an audience-bound on-behalf-of token."""
        form: dict[str, str] = {
            "grant_type": TOKEN_EXCHANGE_GRANT,
            "subject_token": subject_token,
            "subject_token_type": ACCESS_TOKEN_TYPE,
            "requested_token_type": ACCESS_TOKEN_TYPE,
            "audience": audience,
        }
        if scope:
            form["scope"] = scope
        return await self._token_request(form)

    async def service_token(
        self,
        *,
        audience: str | None = None,
        scope: str | None = None,
    ) -> str:
        """Obtain a client-credentials token for a service identity."""
        form: dict[str, str] = {"grant_type": CLIENT_CREDENTIALS_GRANT}
        if audience:
            form["audience"] = audience
        if scope:
            form["scope"] = scope
        return await self._token_request(form)

    async def _token_request(self, form: Mapping[str, str]) -> str:
        client_id, client_secret = self._client_credentials()
        data = {**form, "client_id": client_id, "client_secret": client_secret}
        if self._http_client is not None:
            return await self._post(self._http_client, data)
        async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
            return await self._post(client, data)

    def _client_credentials(self) -> tuple[str, str]:
        client_id = self._settings.oidc_client_id
        client_secret = self._settings.oidc_client_secret
        if not client_id or client_secret is None:
            raise PermanentError(
                ErrorCode.CONFIGURATION,
                "OIDC client credentials are not configured",
            )
        return client_id, client_secret.get_secret_value()

    async def _post(self, client: httpx.AsyncClient, data: Mapping[str, str]) -> str:
        try:
            response = await client.post(self._settings.token_url, data=dict(data))
        except httpx.HTTPError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "token endpoint is unavailable",
                cause=exc,
            ) from exc

        if response.status_code >= _HTTP_SERVER_ERROR:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "token endpoint is unavailable",
            )
        if response.status_code >= _HTTP_BAD_REQUEST:
            code = (
                ErrorCode.FORBIDDEN
                if response.status_code in (401, 403)
                else ErrorCode.INVALID_TOKEN
            )
            raise PermanentError(code, "token endpoint rejected the request")

        try:
            payload = response.json()
        except ValueError as exc:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "token endpoint response is malformed",
                cause=exc,
            ) from exc

        access_token = payload.get("access_token") if isinstance(payload, Mapping) else None
        if not isinstance(access_token, str) or not access_token:
            raise TransientError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "token endpoint response is malformed",
            )
        return access_token
