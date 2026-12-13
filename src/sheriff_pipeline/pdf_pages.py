"""Typed pdfplumber boundary and coordinate-preserving OCR fallback."""

import csv
import re
import shutil
import subprocess
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from io import BytesIO, StringIO

from pdfplumber.page import Page
from PIL import Image, ImageDraw


@dataclass(frozen=True)
class Word:
    """One positioned PDF or OCR token in points from the page's top left."""

    text: str
    x: float
    top: float


type Row = list[Word]


def positioned_words(page: Page, *, ocr: bool) -> list[Word]:
    """Read embedded text or OCR a page that contains only images."""
    words: list[Word] = []
    for token in page.extract_words(x_tolerance=2, y_tolerance=2):
        raw_text: object = token.get("text")
        left: object = token.get("x0")
        top: object = token.get("top")
        if (
            isinstance(raw_text, str)
            and isinstance(left, int | float)
            and isinstance(top, int | float)
        ):
            words.append(Word(raw_text, left, top))
    if not ocr or not page.images or len(words) >= 12:
        return words
    if words and not _has_scan_image(page):
        return words
    return _ocr_words(page)


def _has_scan_image(page: Page) -> bool:
    for image in page.images:
        width: object = image.get("width")
        height: object = image.get("height")
        if (
            isinstance(width, int | float)
            and isinstance(height, int | float)
            and width * height >= 0.65 * page.width * page.height
        ):
            return True
    return False


def _remove_rules(image: Image.Image, min_length: int) -> Image.Image:
    # Long uninterrupted dark runs are ruling lines. Preserve the surrounding
    # pixels so this does not thin small type or alter OCR coordinates.
    pixels = image.point(lambda value: 0 if value < 110 else 255).tobytes()
    runs = re.compile(rb"\x00{" + str(min_length).encode() + rb",}")
    result = image.copy()
    draw = ImageDraw.Draw(result)
    for y in range(image.height):
        row = pixels[y * image.width : (y + 1) * image.width]
        for match in runs.finditer(row):
            draw.line((match.start(), y, match.end() - 1, y), fill=255)
    return result


def _ocr_words(page: Page) -> list[Word]:
    tesseract = shutil.which("tesseract")
    if tesseract is None:
        raise ValueError("Image-only page requires the Tesseract executable")
    image = page.to_image(resolution=300).original.convert("L")
    horizontal = _remove_rules(image, max(1, round(image.width * 180 / 3300)))
    transposed = horizontal.transpose(Image.Transpose.TRANSPOSE)
    vertical = _remove_rules(transposed, max(1, round(image.height * 55 / 2550)))
    clean = vertical.transpose(Image.Transpose.TRANSPOSE)
    data = BytesIO()
    clean.save(data, format="PNG")
    result = subprocess.run(
        [tesseract, "stdin", "stdout", "--psm", "3", "tsv"],
        input=data.getvalue(),
        capture_output=True,
        timeout=75,
        check=False,
    )
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace").strip())
    x_scale, y_scale = page.width / image.width, page.height / image.height
    return [
        Word(
            row["text"].strip(),
            float(row["left"]) * x_scale,
            float(row["top"]) * y_scale,
        )
        for row in csv.DictReader(StringIO(result.stdout.decode()), delimiter="\t")
        if row["level"] == "5" and row["text"] and row["text"].strip()
    ]


def rows_of(words: list[Word]) -> list[Row]:
    """Group tokens into visual lines, compensating for small baseline differences."""
    rows: list[Row] = []
    for word in sorted(words, key=lambda token: token.top):
        if not rows or word.top - rows[-1][0].top > 3.5:
            rows.append([])
        rows[-1].append(word)
    return [sorted(row, key=lambda token: token.x) for row in rows]


def row_text(row: Iterable[Word], left: float = 0, right: float = float("inf")) -> str:
    """Read a visual line or column, from left to right."""
    return " ".join(word.text for word in row if left <= word.x < right)


type Box = tuple[float, float, float, float]


def _box(raw: Mapping[str, object]) -> Box | None:
    x0, top, x1, bottom = (raw.get(key) for key in ("x0", "top", "x1", "bottom"))
    if (
        isinstance(x0, int | float)
        and isinstance(top, int | float)
        and isinstance(x1, int | float)
        and isinstance(bottom, int | float)
    ):
        return x0, top, x1, bottom
    return None


def blank_countysuite_property_box(page: Page, header_top: float) -> Box | None:
    """Confirm that the native, framed property cells contain no source marks."""
    sx, sy = page.width / 792, page.height / 612
    bounds = tuple(x * sx for x in (452.4, 584.4, 665.4, 777.4))
    left, right = bounds[0], bounds[-1]
    heading = header_top * sy
    # The native rules are independent of the word grouping used to extract sales.
    lines = [box for line in page.lines if (box := _box(line)) is not None]
    top_rules = [
        top
        for x0, top, x1, bottom in lines
        if bottom == top
        and x0 <= left
        and x1 >= right - 2 * sx
        and heading - 5 * sy <= top < heading
    ]
    if len(top_rules) != 1:
        return None
    top = top_rules[0]
    bottoms = [
        bottom
        for x0, y, x1, bottom in lines
        if x0 == x1
        and abs(x0 - left) < 2 * sx
        and abs(y - top) < 2 * sy
        and 25 * sy <= bottom - top <= 100 * sy
    ]
    if len(bottoms) != 1:
        return None
    bottom = bottoms[0]
    if not all(
        any(
            x0 == x1
            and abs(x0 - x) < 2 * sx
            and y <= top + 2 * sy
            and abs(end - bottom) < 2 * sy
            for x0, y, x1, end in lines
        )
        for x in bounds
    ) or not any(
        y == end and abs(y - bottom) < 2 * sy and x0 <= left and x1 >= right - 2 * sx
        for x0, y, x1, end in lines
    ):
        return None

    frame = (left, top, right, bottom)
    native_headings: list[str] = []
    for start, end in zip(bounds[:-1], bounds[1:], strict=True):
        chars = [
            (box, str(char.get("text", "")))
            for char in page.chars
            if (box := _box(char)) is not None
            and start < (box[0] + box[2]) / 2 < end
            and top <= box[1] < bottom
            and str(char.get("text", "")).strip()
        ]
        if any(abs(box[1] - heading) > 2 * sy for box, _ in chars):
            return None
        native_headings.append("".join(value for _, value in sorted(chars)).casefold())
    if native_headings != ["property", "municipality", "parcel/taxid:"]:
        return None

    # Images can fill a cell without exposing glyphs. Interior vector marks
    # also make the check inconclusive, even when the text extractor is empty.
    if any(
        x0 < right and x1 > left and y < bottom and end > top
        for obj in page.images
        if (area := _box(obj)) is not None
        for x0, y, x1, end in [area]
    ):
        return None
    if any(
        left + 2 * sx < x0 <= x1 < right - 2 * sx
        and heading + 2 * sy < y <= end < bottom - 2 * sy
        for obj in [*page.lines, *page.curves, *page.rects]
        if (area := _box(obj)) is not None
        for x0, y, x1, end in [area]
        if not (x0 == x1 and any(abs(x0 - x) < 2 * sx for x in bounds))
    ):
        return None
    return frame
