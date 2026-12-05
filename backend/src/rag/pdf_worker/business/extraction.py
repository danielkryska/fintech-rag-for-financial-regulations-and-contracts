from __future__ import annotations

import io
from typing import Any

import pdfplumber
from pdfminer.pdfdocument import PDFEncryptionError
from pdfplumber.utils.exceptions import PdfminerException

from rag.pdf_worker.models import PageLayout, ParsedDocument, TableBlock, TextBlock

PDF_ENCRYPTED = "PDF_ENCRYPTED"
OCR_REQUIRED_V1 = "OCR_REQUIRED_V1"
PDF_UNREADABLE_V1 = "PDF_UNREADABLE_V1"
MIN_TEXT_CHARS_PER_PAGE = 20
_BOX_VALUES = 4


class PdfExtractionError(Exception):
    reason_code: str = PDF_UNREADABLE_V1


class PdfEncrypted(PdfExtractionError):
    reason_code = PDF_ENCRYPTED


class OcrRequired(PdfExtractionError):
    reason_code = OCR_REQUIRED_V1


class PdfUnreadable(PdfExtractionError):
    reason_code = PDF_UNREADABLE_V1


def extract_document(data: bytes) -> ParsedDocument:
    try:
        pdf = pdfplumber.open(io.BytesIO(data))
    except Exception as exc:
        raise _classify(exc) from exc
    try:
        with pdf:
            _require_not_encrypted(pdf)
            pages = tuple(_page_layout(page) for page in pdf.pages)
    except PdfExtractionError:
        raise
    except Exception as exc:
        raise _classify(exc) from exc
    _require_text_layer(pages)
    return ParsedDocument(pages=pages)


def _classify(exc: BaseException) -> PdfExtractionError:
    root = _root_cause(exc)
    if isinstance(root, PDFEncryptionError):
        return PdfEncrypted()
    return PdfUnreadable()


def _root_cause(exc: BaseException) -> BaseException:
    current = exc
    for _ in range(5):
        if isinstance(current, PdfminerException) and current.args:
            wrapped = current.args[0]
            if isinstance(wrapped, BaseException):
                current = wrapped
                continue
        if current.__cause__ is not None:
            current = current.__cause__
            continue
        if current.__context__ is not None:
            current = current.__context__
            continue
        break
    return current


def _require_not_encrypted(pdf: Any) -> None:
    document = getattr(pdf, "doc", None)
    if document is not None and getattr(document, "encryption", None) is not None:
        raise PdfEncrypted()


def _require_text_layer(pages: tuple[PageLayout, ...]) -> None:
    if not pages:
        return
    low_text = sum(1 for page in pages if page.text_char_count < MIN_TEXT_CHARS_PER_PAGE)
    if low_text * 2 > len(pages):
        raise OcrRequired()


def _page_layout(page: Any) -> PageLayout:
    table_boxes: list[tuple[float, float, float, float]] = []
    blocks: list[TextBlock | TableBlock] = []
    for table in page.find_tables():
        box = _box(table.bbox)
        table_boxes.append(box)
        rows = _table_rows(table.extract())
        if rows:
            blocks.append(TableBlock(page_number=int(page.page_number), top=box[1], rows=rows))

    char_count = 0
    for line in page.extract_text_lines():
        text = str(line.get("text") or "").strip()
        if not text or _inside_table(line, table_boxes):
            continue
        chars = line.get("chars") or []
        blocks.append(
            TextBlock(
                page_number=int(page.page_number),
                top=_as_float(line.get("top")),
                text=text,
                size=_line_size(chars),
                bold=_line_bold(chars),
            )
        )
        char_count += len(text)

    blocks.sort(key=lambda block: block.top)
    return PageLayout(
        number=int(page.page_number),
        blocks=tuple(blocks),
        text_char_count=char_count,
    )


def _box(raw: Any) -> tuple[float, float, float, float]:
    if isinstance(raw, tuple) and len(raw) >= _BOX_VALUES:
        return (_as_float(raw[0]), _as_float(raw[1]), _as_float(raw[2]), _as_float(raw[3]))
    return (0.0, 0.0, 0.0, 0.0)


def _inside_table(line: Any, boxes: list[tuple[float, float, float, float]]) -> bool:
    top = _as_float(line.get("top"))
    bottom = _as_float(line.get("bottom"))
    x0 = _as_float(line.get("x0"))
    x1 = _as_float(line.get("x1"))
    for box_x0, box_top, box_x1, box_bottom in boxes:
        if top >= box_top - 1 and bottom <= box_bottom + 1 and x1 > box_x0 and x0 < box_x1:
            return True
    return False


def _line_size(chars: Any) -> float:
    if not isinstance(chars, list) or not chars:
        return 0.0
    return max((_as_float(char.get("size")) for char in chars), default=0.0)


def _line_bold(chars: Any) -> bool:
    if not isinstance(chars, list) or not chars:
        return False
    bold = sum(1 for char in chars if "bold" in str(char.get("fontname", "")).casefold())
    return bold * 2 > len(chars)


def _table_rows(raw: Any) -> tuple[tuple[str, ...], ...]:
    if not isinstance(raw, list):
        return ()
    rows: list[tuple[str, ...]] = []
    for row in raw:
        if not isinstance(row, list):
            continue
        cells = tuple(_cell(value) for value in row)
        if any(cells):
            rows.append(cells)
    return tuple(rows)


def _cell(value: Any) -> str:
    if value is None:
        return ""
    return str(value).replace("\n", " ").replace("|", "\\|").strip()


def _as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
