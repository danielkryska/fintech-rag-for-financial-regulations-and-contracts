"""Build a two-section synthetic PDF for the indexing ranking proof.

The section headings are larger than the body text, so the PDF worker's heading
heuristic yields two sections and therefore two child chunks. Each section
carries a phrase unique to it, which lets the integration test assert a
discriminating top BM25 and top k-NN hit. The first section also carries
invented PII so at least one indexed child has a non-empty ``entityIds``.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_BACKEND = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = REPO_BACKEND / "tests" / "fixtures" / "manual" / "pdfs" / "m7-c4-multisection.pdf"

HEADING_SIZE = 18
BODY_SIZE = 11
HEADING_LEADING = 22
BODY_LEADING = 16
LEFT_MARGIN = 72
TOP_BASELINE = 740

SECTIONS = (
    (
        "1 Custody Identity Record",
        (
            "Customer record: Anna Beispiel",
            "IBAN: CH93 0076 2011 6238 5295 7",
            "Geneva custody ledger reconciliation runs every business day.",
            "The custody ledger is reviewed by the operations desk.",
        ),
    ),
    (
        "2 Retention Policy",
        (
            "Records are retained for seven years before archival.",
            "The Zurich retention schedule is reviewed annually.",
            "Archive disposal follows the synthetic retention schedule.",
            "All names, accounts, and contact details are invented for testing.",
        ),
    ),
)


def build(output: Path = DEFAULT_OUTPUT) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(_pdf_bytes())
    return output


def _pdf_bytes() -> bytes:
    content = _content_stream()
    objects = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R /F2 5 0 R >> >> /Contents 6 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>",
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


def _content_stream() -> bytes:
    operators = ["BT", f"{LEFT_MARGIN} {TOP_BASELINE} Td"]
    for heading, lines in SECTIONS:
        operators.extend(
            [
                f"/F2 {HEADING_SIZE} Tf",
                f"{HEADING_LEADING} TL",
                f"({_escape(heading)}) Tj",
                "T*",
                f"/F1 {BODY_SIZE} Tf",
                f"{BODY_LEADING} TL",
            ]
        )
        for line in lines:
            operators.append(f"({_escape(line)}) Tj")
            operators.append("T*")
    operators.append("ET")
    return "\n".join(operators).encode("latin-1")


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def main() -> None:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT
    print(build(target))


if __name__ == "__main__":
    main()
