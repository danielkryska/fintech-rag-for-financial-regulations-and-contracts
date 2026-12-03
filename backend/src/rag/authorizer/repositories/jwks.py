"""Repository: fetch and cache the IdP JWKS with a 2 s timeout and one retry.

The authorizer's only external call is ``GET /realms/rag/protocol/openid-connect/certs``
(``step3_lvl3_v1_api-authorizer``, repository band ``d-jwks``). ``PyJWKClient``
supports the request timeout and the 600 s key cache but not a retry, so this
repository wraps it: a transient connection failure is retried exactly once,
then the error propagates to ``AuthService`` which fails closed. No token, key,
or claims value is ever logged.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import cast

from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientConnectionError, PyJWKClientError

from rag.commons.auth import JwksClient, SigningKey

logger = logging.getLogger(__name__)

JWKS_FETCH_TIMEOUT_SECONDS = 2.0
JWKS_FETCH_RETRIES = 1
JWKS_CACHE_SECONDS = 600.0

ClientFactory = Callable[..., JwksClient]


def _build_client(uri: str, *, timeout: float, lifespan: float) -> JwksClient:
    return cast(
        JwksClient,
        PyJWKClient(
            uri,
            cache_keys=True,
            cache_jwk_set=True,
            lifespan=lifespan,
            timeout=timeout,
            cooldown_duration=0,
        ),
    )


class JwksRepository:
    """Fetches signing keys by ``kid`` with a bounded timeout and one retry."""

    def __init__(
        self,
        uri: str,
        *,
        timeout_seconds: float = JWKS_FETCH_TIMEOUT_SECONDS,
        retries: int = JWKS_FETCH_RETRIES,
        lifespan: float = JWKS_CACHE_SECONDS,
        client_factory: ClientFactory | None = None,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if retries < 0:
            raise ValueError("retries must be non-negative")
        self._timeout_seconds = timeout_seconds
        self._retries = retries
        factory = client_factory or _build_client
        self._client = factory(uri, timeout=timeout_seconds, lifespan=lifespan)

    @property
    def timeout_seconds(self) -> float:
        """The configured JWKS request timeout, in seconds."""
        return self._timeout_seconds

    def get_signing_key_from_jwt(self, token: str) -> SigningKey:
        """Return the token's signing key, retrying a transient fetch once."""
        for attempt in range(self._retries + 1):
            try:
                return self._client.get_signing_key_from_jwt(token)
            except PyJWKClientConnectionError:
                if attempt >= self._retries:
                    raise
                logger.warning(
                    "jwks fetch failed; retrying once",
                    extra={"event": "jwks_fetch_retry", "attempt": attempt + 1},
                )
        raise PyJWKClientError("JWKS fetch was not attempted")
