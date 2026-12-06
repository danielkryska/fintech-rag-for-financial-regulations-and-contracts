"""Build a text PDF seeded with invented people, identifiers, and contact details.

Every value is fabricated; the example domains (``example.test``) and the
non-routable phone ranges make that explicit. The IBAN and Swiss AHV carry valid
check digits, so the C3 integration proves the rule detectors replace them (an
invalid identifier would correctly stay untouched). The fixture also seeds
German, French, Italian, and Polish names and a birth date.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_BACKEND = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = REPO_BACKEND / "tests" / "fixtures" / "manual" / "pdfs" / "m6-pii-synthetic.pdf"
LINES = (
    "SYNTHETIC PII FIXTURE - NOT REAL DATA",
    "",
    "Customer record: Anna Beispiel",
    "IBAN: CH93 0076 2011 6238 5295 7",
    "Email: anna.beispiel@example.test",
    "Phone: +41 44 000 00 00",
    "AHV: 756.1234.5678.97",
    "Date of birth: 01.02.1980",
    "",
    "Jean Dupont - jean.dupont@example.test - +33 1 00 00 00 00",
    "Mario Rossi - mario.rossi@example.test - +39 02 0000 0000",
    "Jan Nowak - jan.nowak@example.test - +48 22 000 00 00",
    "",
    "All names, accounts, and contact details are invented for testing.",
)
FONT_SIZE = 11
LEADING = 14
LEFT_MARGIN = 72
TOP_BASELINE = 740


def build(output: Path = DEFAULT_OUTPUT) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(_pdf_bytes(LINES))
    return output


def _pdf_bytes(lines: tuple[str, ...]) -> bytes:
    content = _content_stream(lines)
    objects = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Length "
        + str(len(content)).encode("ascii")
        + b" >>\nstream\n"
        + content
        + b"\nendstream",
    )
    document = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(document))
        document += f"{number} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
    xref_offset = len(document)
    document += f"xref\n0 {len(objects) + 1}\n".encode("ascii")
    document += b"0000000000 65535 f \n"
    for offset in offsets:
        document += f"{offset:010d} 00000 n \n".encode("ascii")
    document += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n"
    ).encode("ascii")
    return bytes(document)


def _content_stream(lines: tuple[str, ...]) -> bytes:
    operators = [
        "BT",
        f"/F1 {FONT_SIZE} Tf",
        f"{LEADING} TL",
        f"{LEFT_MARGIN} {TOP_BASELINE} Td",
    ]
    for index, line in enumerate(lines):
        if index:
            operators.append("T*")
        operators.append(f"({_escape(line)}) Tj")
    operators.append("ET")
    return "\n".join(operators).encode("latin-1")


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def main() -> None:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT
    print(build(target))


if __name__ == "__main__":
    main()
