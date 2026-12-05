"""Build an image-only PDF with no text layer.

The generated file behaves like a scan: every page is a raster image, so
pdfplumber extracts no characters and the PDF worker quarantines it with
``OCR_REQUIRED_V1``. Content is drawn from constant strings, which keeps the
output byte-for-byte reproducible.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw

REPO_BACKEND = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = REPO_BACKEND / "tests" / "fixtures" / "manual" / "pdfs" / "m3-scanned-no-text.pdf"
PAGE_SIZE = (612, 792)
PAGES = 2
RESOLUTION = 72.0


def build(output: Path = DEFAULT_OUTPUT) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    pages = [_render_page(number) for number in range(1, PAGES + 1)]
    pages[0].save(
        output,
        format="PDF",
        save_all=True,
        append_images=pages[1:],
        resolution=RESOLUTION,
        title="Synthetic scanned fixture",
        creationDate=time.gmtime(0),
        modDate=time.gmtime(0),
    )
    return output


def _render_page(number: int) -> Image.Image:
    image = Image.new("RGB", PAGE_SIZE, "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((48, 48, PAGE_SIZE[0] - 48, PAGE_SIZE[1] - 48), outline="gray")
    draw.text((72, 72), f"SCANNED SAMPLE - PAGE {number}", fill="black")
    draw.text(
        (72, 104), "Synthetic fixture. This page has no extractable text layer.", fill="black"
    )
    return image


def main() -> None:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUTPUT
    print(build(target))


if __name__ == "__main__":
    main()
