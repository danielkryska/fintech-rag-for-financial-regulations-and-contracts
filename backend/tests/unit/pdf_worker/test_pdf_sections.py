from __future__ import annotations

from rag.pdf_worker.business.sections import build_sections
from rag.pdf_worker.models import PageLayout, ParsedDocument, TableBlock, TextBlock


def _document(*pages: PageLayout) -> ParsedDocument:
    return ParsedDocument(pages=tuple(pages))


def _page(number: int, *blocks: TextBlock | TableBlock) -> PageLayout:
    chars = sum(len(block.text) for block in blocks if isinstance(block, TextBlock))
    return PageLayout(number=number, blocks=tuple(blocks), text_char_count=chars)


BODY = "this is ordinary body text that keeps the median at ten points"


def test_numbered_and_large_font_headings_build_a_nested_tree() -> None:
    document = _document(
        _page(
            1,
            TextBlock(1, 10.0, "1 Introduction", 20.0, bold=False),
            TextBlock(1, 30.0, BODY, 10.0, bold=False),
            TextBlock(1, 50.0, "1.1 Scope", 14.0, bold=False),
            TextBlock(1, 70.0, BODY, 10.0, bold=False),
            TextBlock(1, 90.0, "2 Terms", 10.0, bold=True),
            TextBlock(1, 110.0, BODY, 10.0, bold=False),
        )
    )

    sections = build_sections(document)

    assert [section.path for section in sections] == [
        ("1 Introduction",),
        ("1 Introduction", "1.1 Scope"),
        ("2 Terms",),
    ]
    assert [section.level for section in sections] == [1, 2, 1]
    assert sections[0].text.startswith("1 Introduction")
    assert BODY in sections[0].text


def test_bold_unumbered_text_is_not_a_heading() -> None:
    document = _document(
        _page(
            1,
            TextBlock(1, 10.0, "1 Introduction", 20.0, bold=True),
            TextBlock(1, 30.0, "Important", 10.0, bold=True),
            TextBlock(1, 50.0, BODY, 10.0, bold=False),
        )
    )

    sections = build_sections(document)

    assert [section.path for section in sections] == [("1 Introduction",)]
    assert "Important" in sections[0].text


def test_a_table_becomes_markdown_inside_its_section() -> None:
    document = _document(
        _page(
            1,
            TextBlock(1, 10.0, "1 Introduction", 20.0, bold=False),
            TextBlock(1, 30.0, BODY, 10.0, bold=False),
            TableBlock(1, 50.0, rows=(("Name", "Value"), ("Alpha", "1"))),
        )
    )

    sections = build_sections(document)

    assert "|Name | Value|" in sections[0].text
    assert "|Alpha | 1|" in sections[0].text


def test_content_before_the_first_heading_becomes_the_preamble() -> None:
    document = _document(
        _page(
            1,
            TextBlock(1, 10.0, "Document title page", 10.0, bold=False),
            TextBlock(1, 30.0, "1 Introduction", 20.0, bold=False),
            TextBlock(1, 50.0, BODY, 10.0, bold=False),
        )
    )

    sections = build_sections(document)

    assert sections[0].path == ("Preamble",)
    assert "Document title page" in sections[0].text


def test_duplicate_heading_paths_are_disambiguated() -> None:
    document = _document(
        _page(
            1,
            TextBlock(1, 10.0, "4.2 Exclusions", 20.0, bold=False),
            TextBlock(1, 30.0, BODY, 10.0, bold=False),
            TextBlock(1, 50.0, "4.2 Exclusions", 20.0, bold=False),
            TextBlock(1, 70.0, BODY, 10.0, bold=False),
        )
    )

    sections = build_sections(document)

    assert [section.path for section in sections] == [
        ("4.2 Exclusions",),
        ("4.2 Exclusions (2)",),
    ]


def test_a_zero_median_does_not_promote_plain_lines_to_headings() -> None:
    document = _document(
        _page(
            1,
            TextBlock(1, 10.0, "plain body line", 0.0, bold=False),
            TextBlock(1, 30.0, "2 Terms", 0.0, bold=True),
            TextBlock(1, 50.0, "more plain body", 0.0, bold=False),
        )
    )

    sections = build_sections(document)

    assert [section.path for section in sections] == [("Preamble",), ("2 Terms",)]


def test_page_ranges_cover_the_section_segments() -> None:
    document = _document(
        _page(1, TextBlock(1, 10.0, "1 Introduction", 20.0, bold=False)),
        _page(2, TextBlock(2, 10.0, BODY, 10.0, bold=False)),
    )

    sections = build_sections(document)

    assert sections[0].page_start == 1
    assert sections[0].page_end == 2
    assert sections[0].page_span(0, 4) == (1, 1)
