"""Intake quota decision.

Exhaustion and quota-store failures both degrade to retrieval-only; a question
is never refused for quota. ADR-0012 makes the store a soft dependency, so an
outage fails closed to the cheaper path instead of blocking the user.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from rag.bff.models import QueryMode
from rag.bff.repositories.quota import QuotaRepository
from rag.commons.errors import AppError

logger = logging.getLogger(__name__)


class QuotaGate:
    def __init__(
        self,
        quota: QuotaRepository,
        *,
        reserve_tokens: int,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._quota = quota
        self._reserve_tokens = reserve_tokens
        self._clock = clock

    async def mode_for(self, *, tenant: str, user_id: str) -> QueryMode:
        try:
            reserved = await self._quota.try_reserve(
                tenant=tenant,
                user_id=user_id,
                tokens=self._reserve_tokens,
                now=self._clock(),
            )
        except AppError as exc:
            logger.warning("quota check degraded code=%s", exc.code)
            return "retrievalOnly"
        except Exception:  # an unexpected quota failure must not block the intake
            logger.warning("quota check degraded code=INTERNAL")
            return "retrievalOnly"
        return "normal" if reserved else "retrievalOnly"
