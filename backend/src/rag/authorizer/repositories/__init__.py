"""Repository layer for the API Gateway authorizer.

The only external call the authorizer makes is the JWKS fetch; it owns no data
store and writes no audit record (see ``step3_lvl3_v1_api-authorizer``).
"""

from __future__ import annotations

from rag.authorizer.repositories.jwks import JWKS_FETCH_TIMEOUT_SECONDS, JwksRepository

__all__ = ["JWKS_FETCH_TIMEOUT_SECONDS", "JwksRepository"]
