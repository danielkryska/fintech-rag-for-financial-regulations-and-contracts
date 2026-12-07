from __future__ import annotations

from rag.pii_worker.business.chunk_file import map_core_offsets, remap_core_offsets


def test_a_replacement_before_the_core_shifts_both_boundaries() -> None:
    assert map_core_offsets((5, 15), [(0, 2, "<AB>")]) == (7, 17)


def test_a_replacement_inside_the_core_shifts_the_end_only() -> None:
    assert map_core_offsets((0, 20), [(5, 7, "<ABCD>")]) == (0, 24)


def test_a_replacement_straddling_the_start_includes_the_placeholder() -> None:
    assert map_core_offsets((5, 15), [(3, 7, "<X>")]) == (3, 14)


def test_a_replacement_straddling_the_end_includes_the_placeholder() -> None:
    assert map_core_offsets((5, 15), [(12, 18, "<X>")]) == (5, 15)


def test_a_replacement_ending_at_the_start_stays_outside_the_core() -> None:
    assert map_core_offsets((5, 15), [(4, 5, "<X>")]) == (7, 17)


def test_a_whole_text_core_maps_to_the_whole_redacted_text() -> None:
    assert map_core_offsets((0, 20), [(5, 7, "<ABCD>")]) == (0, 24)


def test_remap_keeps_parent_chunks_without_a_core_and_clamps_children() -> None:
    raw = {
        "chunks": [
            {"id": "parent", "isParent": True, "text": "parent"},
            {
                "id": "child",
                "isParent": False,
                "core": [5, 15],
                "text": "0123456789abcdefghij",
            },
        ]
    }

    remap_core_offsets(
        raw,
        [[], [(3, 7, "<X>")]],
        ["parent", "012<X>789abcdefghij"],
    )

    assert "core" not in raw["chunks"][0]
    assert raw["chunks"][1]["core"] == [3, 14]
