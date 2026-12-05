from __future__ import annotations

_CELL_SEPARATOR = " | "


def to_markdown(rows: tuple[tuple[str, ...], ...]) -> str:
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    normalised = [(*row, *("" for _ in range(width - len(row)))) for row in rows]
    header = _row(normalised[0])
    separator = _row(tuple("---" for _ in range(width)))
    body = [_row(row) for row in normalised[1:]]
    return "\n".join([header, separator, *body])


def _row(cells: tuple[str, ...]) -> str:
    return f"|{_CELL_SEPARATOR.join(cells)}|"
