"""RFC 9562 UUID version 7, the message id used across the query path.

Python 3.12 has no ``uuid.uuid7``; the timestamp prefix keeps message ids
sortable by intake time while the random tail keeps them unique.
"""

from __future__ import annotations

import os
import time
import uuid

_VERSION_BITS = 0x7
_VARIANT_BITS = 0b10
_RAND_A_BITS = 12
_RAND_B_BITS = 62
_TIMESTAMP_BITS = 48
_VARIANT_SHIFT = 62
_VERSION_SHIFT = 76
_TIMESTAMP_SHIFT = 80
_NANOSECONDS_PER_MILLISECOND = 1_000_000


def uuid7(*, timestamp_ms: int | None = None) -> uuid.UUID:
    milliseconds = (
        timestamp_ms if timestamp_ms is not None else time.time_ns() // _NANOSECONDS_PER_MILLISECOND
    )
    rand_a = int.from_bytes(os.urandom(2), "big") & ((1 << _RAND_A_BITS) - 1)
    rand_b = int.from_bytes(os.urandom(8), "big") & ((1 << _RAND_B_BITS) - 1)
    value = (
        ((milliseconds & ((1 << _TIMESTAMP_BITS) - 1)) << _TIMESTAMP_SHIFT)
        | (_VERSION_BITS << _VERSION_SHIFT)
        | (rand_a << 64)
        | (_VARIANT_BITS << _VARIANT_SHIFT)
        | rand_b
    )
    return uuid.UUID(int=value)
