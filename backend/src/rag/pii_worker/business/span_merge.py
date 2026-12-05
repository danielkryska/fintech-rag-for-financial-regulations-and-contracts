"""Merge rule and NER spans without overlaps."""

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
    # Rules carry validated identifiers, so they win any overlap.
    ordered = sorted(
        candidates,
        key=lambda span: (span.layer is not Layer.RULE, span.start, -(span.end - span.start)),
    )
    accepted: list[DetectedSpan] = []
    for span in ordered:
        if any(_overlaps(span, kept) for kept in accepted):
            continue
        accepted.append(span)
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


def _overlaps(left: DetectedSpan, right: DetectedSpan) -> bool:
    return left.start < right.end and right.start < left.end
