from __future__ import annotations

from typing import Any

import pytest
from pdfminer.pdfdocument import PDFPasswordIncorrect
from pdfminer.pdfparser import PDFSyntaxError
from pdfplumber.utils.exceptions import PdfminerException

from rag.pdf_worker.business import extraction
from rag.pdf_worker.business.extraction import (
    OcrRequired,
    PdfEncrypted,
    PdfUnreadable,
    extract_document,
)
from rag.pdf_worker.business.sections import build_sections
from rag.pdf_worker.business.tables import to_markdown
from rag.pdf_worker.models import TableBlock, TextBlock


class FakeTable:
    def __init__(self, bbox: tuple[float, float, float, float], rows: list[list[str | None]]):
        self.bbox = bbox
        self._rows = rows

    def extract(self) -> list[list[str | None]]:
        return self._rows


class FakePage:
    def __init__(
        self,
        number: int,
        *,
        lines: list[dict[str, Any]] | None = None,
        tables: list[FakeTable] | None = None,
    ) -> None:
        self.page_number = number
        self._lines = lines or []
        self._tables = tables or []

    def find_tables(self) -> list[FakeTable]:
        return self._tables

    def extract_text_lines(self) -> list[dict[str, Any]]:
        return self._lines


class FakePdf:
    def __init__(self, pages: list[FakePage], *, doc: Any = None) -> None:
        self.pages = pages
        self.doc = doc

    def __enter__(self) -> FakePdf:
        return self

    def __exit__(self, *args: object) -> bool:
        return False


class EncryptedDoc:
    encryption = ("algorithm", object())


def _line(  # noqa: PLR0913 - a test line builder
    text: str,
    top: float,
    *,
    size: float = 10.0,
    bold: bool = False,
    bottom: float | None = None,
    x0: float = 0.0,
    x1: float = 200.0,
) -> dict[str, Any]:
    fontname = "Helvetica-Bold" if bold else "Helvetica"
    return {
        "text": text,
        "top": top,
        "bottom": bottom if bottom is not None else top + size,
        "x0": x0,
        "x1": x1,
        "chars": [{"size": size, "fontname": fontname} for _ in text],
    }


LONG_BODY = "This paragraph contains comfortably more than twenty characters."


def _open(monkeypatch: pytest.MonkeyPatch, value: Any) -> None:
    def fake_open(*args: Any, **kwargs: Any) -> Any:
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(extraction.pdfplumber, "open", fake_open)


def test_extracts_line_size_and_bold(monkeypatch: pytest.MonkeyPatch) -> None:
    page = FakePage(
        1,
        lines=[
            _line("1 Introduction", 10.0, size=18.0, bold=True),
            _line(LONG_BODY, 40.0),
        ],
    )
    _open(monkeypatch, FakePdf([page]))

    document = extract_document(b"%PDF-1.4")

    blocks = document.pages[0].blocks
    assert isinstance(blocks[0], TextBlock)
    assert blocks[0].text == "1 Introduction"
    assert blocks[0].size == 18.0
    assert blocks[0].bold is True
    assert isinstance(blocks[1], TextBlock)
    assert blocks[1].bold is False


def test_a_table_becomes_a_table_block_and_its_lines_are_excluded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = FakePage(
        1,
        lines=[
            _line("1 Introduction", 10.0, size=18.0),
            _line(LONG_BODY, 30.0),
            _line("Alpha cell", 60.0, x0=10.0, x1=90.0),
            _line("Tail paragraph after the table, still long enough.", 120.0),
        ],
        tables=[FakeTable((0.0, 40.0, 200.0, 100.0), [["Name", "Value"], ["Alpha", "1"]])],
    )
    _open(monkeypatch, FakePdf([page]))

    document = extract_document(b"%PDF-1.4")

    texts = [block.text for block in document.pages[0].blocks if isinstance(block, TextBlock)]
    assert "Alpha cell" not in texts
    table = next(block for block in document.pages[0].blocks if isinstance(block, TableBlock))
    assert table.rows == (("Name", "Value"), ("Alpha", "1"))
    assert to_markdown(table.rows) == "|Name | Value|\n|--- | ---|\n|Alpha | 1|"


def test_encrypted_pdf_reports_pdf_encrypted(monkeypatch: pytest.MonkeyPatch) -> None:
    _open(monkeypatch, PDFPasswordIncorrect("locked"))

    with pytest.raises(PdfEncrypted):
        extract_document(b"%PDF-1.4")


def test_wrapped_encryption_is_reported_as_pdf_encrypted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _open(monkeypatch, PdfminerException(PDFPasswordIncorrect("locked")))

    with pytest.raises(PdfEncrypted):
        extract_document(b"%PDF-1.4")


def test_an_openable_encrypted_document_is_reported_as_pdf_encrypted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _open(monkeypatch, FakePdf([FakePage(1)], doc=EncryptedDoc()))

    with pytest.raises(PdfEncrypted):
        extract_document(b"%PDF-1.4")


def test_corrupt_pdf_reports_pdf_unreadable(monkeypatch: pytest.MonkeyPatch) -> None:
    _open(monkeypatch, PDFSyntaxError("bad xref"))

    with pytest.raises(PdfUnreadable):
        extract_document(b"%PDF-1.4")


def test_wrapped_syntax_error_reports_pdf_unreadable(monkeypatch: pytest.MonkeyPatch) -> None:
    _open(monkeypatch, PdfminerException(PDFSyntaxError("bad xref")))

    with pytest.raises(PdfUnreadable):
        extract_document(b"%PDF-1.4")


def test_unexpected_parser_error_reports_pdf_unreadable(monkeypatch: pytest.MonkeyPatch) -> None:
    _open(monkeypatch, ValueError("boom"))

    with pytest.raises(PdfUnreadable):
        extract_document(b"%PDF-1.4")


def test_more_than_half_of_pages_without_text_require_ocr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages = [FakePage(1, lines=[_line("short", 10.0)]), FakePage(2, lines=[_line("tiny", 10.0)])]
    _open(monkeypatch, FakePdf(pages))

    with pytest.raises(OcrRequired):
        extract_document(b"%PDF-1.4")


def test_half_of_pages_with_text_do_not_require_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    pages = [FakePage(1, lines=[_line("short", 10.0)]), FakePage(2, lines=[_line(LONG_BODY, 10.0)])]
    _open(monkeypatch, FakePdf(pages))

    document = extract_document(b"%PDF-1.4")

    assert len(document.pages) == 2


def test_empty_document_is_parsed_without_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    _open(monkeypatch, FakePdf([]))

    document = extract_document(b"%PDF-1.4")

    assert document.pages == ()


def _build_pdf(commands: list[str]) -> bytes:
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R /F2 6 0 R >> >> >>"
        ),
    ]
    stream = "\n".join(commands).encode()
    objects.append(
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"
    )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")

    output = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(output))
        output += f"{number} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref_position = len(output)
    output += b"xref\n0 " + str(len(objects) + 1).encode() + b"\n0000000000 65535 f \n"
    for offset in offsets:
        output += f"{offset:010d} 00000 n \n".encode()
    output += (
        b"trailer\n<< /Size "
        + str(len(objects) + 1).encode()
        + b" /Root 1 0 R >>\nstartxref\n"
        + str(xref_position).encode()
        + b"\n%%EOF\n"
    )
    return bytes(output)


def test_a_real_pdf_is_parsed_into_headings_and_body() -> None:
    data = _build_pdf(
        [
            "BT /F1 18 Tf 72 700 Td (1 Introduction) Tj ET",
            "BT /F1 10 Tf 72 650 Td (This paragraph contains more than twenty characters.) Tj ET",
            "BT /F2 10 Tf 72 600 Td (2 Terms) Tj ET",
            "BT /F1 10 Tf 72 560 Td "
            "(This second paragraph also has more than twenty characters.) Tj ET",
        ]
    )

    document = extract_document(data)
    sections = build_sections(document)

    assert [section.path for section in sections] == [("1 Introduction",), ("2 Terms",)]
    sizes = [block.size for block in document.pages[0].blocks if isinstance(block, TextBlock)]
    assert max(sizes) >= 17
