"""Queue error handling shared by the worker routes.

The route's global error handler turns an :class:`AppError` into an SQS
visibility change: permanent failures become visible immediately (the message
goes to the DLQ after the redrive policy), transient failures back off.
"""

from __future__ import annotations

from rag.commons.errors.app_error import AppError
from rag.commons.errors.codes import TRANSIENT_BACKOFF_SECONDS


def visibility_timeout_for(error: AppError, receive_count: int) -> int:
    """Return the SQS visibility timeout in seconds for a failed message.

    ``receive_count`` is SQS's ``ApproximateReceiveCount`` for the current
    delivery (1 for the first receive).
    """
    if not error.is_transient:
        return 0
    index = min(max(receive_count, 1), len(TRANSIENT_BACKOFF_SECONDS)) - 1
    return TRANSIENT_BACKOFF_SECONDS[index]
