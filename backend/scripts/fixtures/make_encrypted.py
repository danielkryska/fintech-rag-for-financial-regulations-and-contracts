"""Build a password-protected PDF.

pdfplumber cannot open the file without the password, so the PDF worker
quarantines it with ``PDF_ENCRYPTED``. The writer embeds no timestamp and uses
deterministic metadata, so the output is reproducible.
"""

from __future__ import annotations

import sys
from pathlib import Path

from pypdf import PdfWriter

REPO_BACKEND = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = (
    REPO_BACKEND / "tests" / "fixtures" / "manual" / "pdfs" / "m4-encrypted-password.pdf"
)
USER_PASSWORD = "synthetic-user-password"  # noqa: S105 - fixture value, not a credential
OWNER_PASSWORD = "synthetic-owner-password"  # noqa: S105 - fixture value, not a credential


def build(output: Path = DEFAULT_OUTPUT) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    writer.add_metadata(
        {
            "/Title": "Synthetic encrypted fixture",
            "/Author": "synthetic",
            "/Subject": "Password-protected PDF for manual upload checks",
        }
    )
    writer.encrypt(
        user_password=USER_PASSWORD,
        owner_password=OWNER_PASSWORD,
        algorithm="RC4-128",
    )
    with output.open("wb") as handle:
        writer.write(handle)
    return output


def main() -> None:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT
    print(build(target))


if __name__ == "__main__":
    main()
