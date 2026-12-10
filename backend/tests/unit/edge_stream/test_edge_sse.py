from __future__ import annotations

from edge_fakes import MSG_ID, event

from rag.edge_stream.business.sse import keepalive_frame, parse_last_event_id, sse_frame


def test_sse_frame_carries_the_entry_id_event_and_data() -> None:
    frame = sse_frame("1730000000000-0", event(2, "token", text="Hello"))

    assert frame.startswith("id: 1730000000000-0\n")
    assert "event: token\n" in frame
    assert 'data: {"msgId"' in frame
    assert frame.endswith("\n\n")


def test_a_synthetic_frame_has_no_id() -> None:
    frame = sse_frame(None, event(1, "status", status="budget_exhausted"))

    assert not frame.startswith("id:")
    assert "event: status\n" in frame


def test_keepalive_is_an_sse_comment() -> None:
    assert keepalive_frame() == ": keepalive\n\n"


def test_a_valid_last_event_id_is_kept() -> None:
    assert parse_last_event_id("1730000000000-0") == "1730000000000-0"


def test_a_missing_or_malformed_last_event_id_starts_at_zero() -> None:
    assert parse_last_event_id(None) == "0-0"
    assert parse_last_event_id("") == "0-0"
    assert parse_last_event_id("nonsense") == "0-0"
    assert parse_last_event_id("1-2-3") == "0-0"


def test_the_event_message_id_is_the_path_message_id() -> None:
    frame = sse_frame("1-0", event(1, "final", outcome="answered"))
    assert MSG_ID in frame
