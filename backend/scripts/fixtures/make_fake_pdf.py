"""Build a minimal DOCX and save it under a ``.pdf`` name.

Registration streams the first bytes and requires ``%PDF-``; a ZIP container
starts with ``PK\\x03\\x04``, so the orchestrator quarantines the upload with
``UNSUPPORTED_FORMAT_V1``. Fixed ZIP timestamps keep the output reproducible.
"""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

REPO_BACKEND = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = REPO_BACKEND / "tests" / "fixtures" / "manual" / "pdfs" / "m5-docx-renamed.pdf"
ZIP_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
FILES = {
    "[Content_Types].xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '<Default Extension="xml" ContentType="application/xml"/>\n'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
        'officedocument.wordprocessingml.document.main+xml"/>\n'
        "</Types>\n"
    ),
    "_rels/.rels": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
        'officeDocument" Target="word/document.xml"/>\n'
        "</Relationships>\n"
    ),
    "word/document.xml": (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">\n'
        "<w:body><w:p><w:r><w:t>Synthetic word-processing document, not a PDF.</w:t>"
        "</w:r></w:p></w:body>\n"
        "</w:document>\n"
    ),
}


def build(output: Path = DEFAULT_OUTPUT) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, text in FILES.items():
            entry = zipfile.ZipInfo(name, date_time=ZIP_TIMESTAMP)
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o600 << 16
            archive.writestr(entry, text.encode("utf-8"))
    return output


def main() -> None:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT
    print(build(target))


if __name__ == "__main__":
    main()
