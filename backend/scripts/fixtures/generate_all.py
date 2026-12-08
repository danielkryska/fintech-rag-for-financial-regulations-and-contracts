"""Regenerate every synthetic manual-upload fixture.

Run from the repository root with ``make fixtures`` or from ``backend`` with
``poetry run python scripts/fixtures/generate_all.py``. Outputs default to
``backend/tests/fixtures/manual/pdfs`` and are committed; only invented data is
written.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_DIR = HERE.parents[1] / "tests" / "fixtures" / "manual" / "pdfs"
GENERATORS = {
    "make_scanned": "m3-scanned-no-text.pdf",
    "make_encrypted": "m4-encrypted-password.pdf",
    "make_fake_pdf": "m5-docx-renamed.pdf",
    "make_pii_pdf": "m6-pii-synthetic.pdf",
    "make_c4_multisection_pdf": "m7-c4-multisection.pdf",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_DIR)
    args = parser.parse_args()
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for module_name, filename in GENERATORS.items():
        module = importlib.import_module(module_name)
        path = module.build(args.output_dir / filename)
        print(f"{path.name}\t{path.stat().st_size} bytes")


if __name__ == "__main__":
    main()
