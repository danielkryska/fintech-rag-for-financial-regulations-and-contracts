from __future__ import annotations

import uuid

from rag.commons.uuid7 import uuid7

_MILLISECOND_MASK = (1 << 48) - 1


def _timestamp_ms(value: uuid.UUID) -> int:
    return (value.int >> 80) & _MILLISECOND_MASK


def test_uuid7_sets_the_version_and_variant_bits() -> None:
    value = uuid7(timestamp_ms=1_700_000_000_000)

    assert value.version == 7
    assert value.variant == uuid.RFC_4122
    assert _timestamp_ms(value) == 1_700_000_000_000


def test_uuid7_is_unique_across_calls() -> None:
    values = {uuid7() for _ in range(1_000)}

    assert len(values) == 1_000


def test_uuid7_ids_sort_by_timestamp() -> None:
    earlier = uuid7(timestamp_ms=1_700_000_000_000)
    later = uuid7(timestamp_ms=1_700_000_000_001)

    assert str(earlier) < str(later)
