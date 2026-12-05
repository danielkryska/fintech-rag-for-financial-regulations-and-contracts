"""Merge rule and NER spans, clipping overlaps instead of losing text."""

from __future__ import annotations

from collections.abc import Sequence

from rag.pii_worker.business.models import DetectedSpan, Layer, Mention


def merge_spans(
    text: str,
    span_groups: Sequence[Sequence[DetectedSpan]],
) -> list[Mention]:
    candidates = [
        span for group in span_groups for span in group if 0 <= span.start < span.end <= len(text)
    ]
    # Rules carry validated identifiers, so they win any overlap. A lower-priority
    # span is clipped to its uncovered text rather than dropped: an NER span that
    # over-extends across an e-mail must not take the name with it.
    ordered = sorted(
        candidates,
        key=lambda span: (span.layer is not Layer.RULE, span.start, -(span.end - span.start)),
    )
    accepted: list[DetectedSpan] = []
    for span in ordered:
        for part in _uncovered(span, accepted):
            if _has_alnum(text, part):
                accepted.append(part)
    accepted.sort(key=lambda span: span.start)
    return [
        Mention(
            start=span.start,
            end=span.end,
            type=span.type,
            text=text[span.start : span.end],
            score=span.score,
            layer=span.layer,
        )
        for span in accepted
    ]


def _uncovered(span: DetectedSpan, accepted: Sequence[DetectedSpan]) -> list[DetectedSpan]:
    segments = [(span.start, span.end)]
    for kept in accepted:
        segments = _subtract(segments, kept)
        if not segments:
            break
    return [
        DetectedSpan(
            start=start,
            end=end,
            type=span.type,
            score=span.score,
            layer=span.layer,
        )
        for start, end in segments
    ]


def _subtract(
    segments: Sequence[tuple[int, int]],
    kept: DetectedSpan,
) -> list[tuple[int, int]]:
    result: list[tuple[int, int]] = []
    for start, end in segments:
        if kept.end <= start or kept.start >= end:
            result.append((start, end))
            continue
        if start < kept.start:
            result.append((start, kept.start))
        if kept.end < end:
            result.append((kept.end, end))
    return result


def _has_alnum(text: str, span: DetectedSpan) -> bool:
    return any(char.isalnum() for char in text[span.start : span.end])
