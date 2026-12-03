"""Business logic: verify the token, forward claims, allow or deny.

The authorizer authenticates only. It verifies RS256, issuer, audience
``rag-bff``, ``exp``/``nbf``, and ``azp``; it then forwards the signed
``groups``/``roles`` claims unmodified. It never resolves entitlements or calls
the directory; the file service/BFF do that at query time (ADR-0011).

The JWKS fetch is owned by ``AuthService`` (the repository layer). This service
keeps the bounded 60 s allow cache and never stores the clear token.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from dataclasses import dataclass

from rag.authorizer.cache import CacheWrite, ResultCache
from rag.authorizer.events import REQUEST_TYPE, AuthorizerEvent
from rag.authorizer.models import AuthorizedCaller, Decision
from rag.commons.auth import AuthService, Claims
from rag.commons.errors import AppError, ErrorCode

DEFAULT_AUDIENCE = "rag-bff"
DEFAULT_AZP_ALLOWLIST: frozenset[str] = frozenset({"rag-web", "rag-eval-user"})
DEFAULT_RESULT_CACHE_SECONDS = 60.0

#: Routes the authorizer may allow. ``/health`` stays open and is not here, and
#: CORS preflight (OPTIONS) is answered by API Gateway itself.
DOCUMENT_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/documents"),
        ("GET", "/documents"),
        ("GET", "/documents/{docId}"),
        ("PATCH", "/documents/{docId}"),
        ("DELETE", "/documents/{docId}"),
    }
)


@dataclass(frozen=True, slots=True)
class AuthorizerConfig:
    """Static authorizer policy: audience, azp allowlist, routes, cache TTL."""

    audience: str = DEFAULT_AUDIENCE
    azp_allowlist: frozenset[str] = DEFAULT_AZP_ALLOWLIST
    allowed_routes: frozenset[tuple[str, str]] = DOCUMENT_ROUTES
    cache_ttl_seconds: float = DEFAULT_RESULT_CACHE_SECONDS


class AuthorizerService:
    """One authorizer decision per invocation; authentication only."""

    def __init__(
        self,
        auth: AuthService,
        config: AuthorizerConfig | None = None,
        *,
        cache: ResultCache[Decision] | None = None,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self._auth = auth
        self._config = config or AuthorizerConfig()
        self._cache: ResultCache[Decision] = cache or ResultCache(
            ttl_seconds=self._config.cache_ttl_seconds
        )
        self._wall_clock = wall_clock
        # Caching is a decorator over the verify step, not a manual get/put at
        # every call site. Only allows are cached: ``_verify`` returns a plain
        # ``Decision`` for a denial, which the decorator never stores.
        self._cached_verify: Callable[[str, str], Decision] = self._cache.cached_decision(
            key=_cache_key
        )(self._verify)

    def authorize(self, event: AuthorizerEvent) -> Decision:
        """Authenticate the request and return an allow or deny decision."""
        route = event.route()
        if event.type != REQUEST_TYPE or route is None or route not in self._config.allowed_routes:
            return Decision(reason=ErrorCode.FORBIDDEN)
        token = event.bearer_token()
        if token is None:
            return Decision(reason=ErrorCode.INVALID_TOKEN)
        return self._cached_verify(token, event.method_arn)

    def _verify(self, token: str, method_arn: str) -> Decision | CacheWrite[Decision]:
        try:
            claims = self._auth.verify(token, audience=self._config.audience)
        except AppError as exc:
            return Decision(reason=exc.code)
        if claims.azp not in self._config.azp_allowlist:
            return Decision(reason=ErrorCode.INVALID_TOKEN)
        if not claims.tenant:
            return Decision(reason=ErrorCode.ENTITLEMENT_MISSING)
        caller = _caller_from(claims, claims.tenant)
        return CacheWrite(
            value=Decision(caller=caller),
            ttl_seconds=self._cache_ttl(claims.exp),
        )

    def _cache_ttl(self, token_expiry: int) -> float:
        remaining = token_expiry - self._wall_clock()
        return min(self._config.cache_ttl_seconds, remaining)


def _caller_from(claims: Claims, tenant: str) -> AuthorizedCaller:
    return AuthorizedCaller(
        user_id=claims.sub,
        tenant=tenant,
        groups=claims.groups,
        roles=claims.roles,
        scope=claims.scope,
        azp=claims.azp,
    )


def _cache_key(token: str, method_arn: str) -> str:
    digest = hashlib.sha256()
    digest.update(method_arn.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(token.encode("utf-8"))
    return digest.hexdigest()
