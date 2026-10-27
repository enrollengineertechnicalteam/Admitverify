"""Step 1 of the document pipeline: turn an upload into an image and reject unreadable scans.

PDFs are rendered (page 1) with PyMuPDF; the image is then checked with OpenCV for size and
blur (variance of the Laplacian: low variance = few sharp edges = blurry).
"""

from __future__ import annotations

import cv2
import numpy as np
import pymupdf

ALLOWED = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
RENDER_DPI = 200
MIN_SHORT_SIDE = 600  # px; below this text on a marksheet is not legible
BLUR_VERY = 40.0
BLUR_WARN = 100.0
MAX_PIXELS = 10_000 * 10_000  # decoded size of an image we accept; a "decompression bomb" is small on disk and huge in memory
MAX_RENDER_PIXELS = 25_000_000  # a PDF page is rendered at RENDER_DPI, or lower when the page is oversized
MIN_RENDER_DPI = 36
BLUR_WIDTH = 1200  # measure blur at a fixed width so big and small scans compare fairly


class QualityError(ValueError):
    """The file cannot be opened at all; the message is shown to the student."""


def image_size(data: bytes) -> tuple[int, int] | None:
    """Width and height read from the PNG or JPEG header, without decoding the picture."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7 or marker == 0xFF:
                i += 1 if marker == 0xFF else 2
                continue
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):  # start-of-frame
                return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
            i += 2 + int.from_bytes(data[i + 2:i + 4], "big")
    return None


def analyse(data: bytes, ext: str) -> tuple[bytes | None, int, float, bool, str | None]:
    """Returns (rendered PNG for PDFs else None, page count, blur score, very_blurry, soft warning or None).

    Only a file that cannot be read is rejected. A very blurry or tiny scan is flagged instead, so the
    upload is kept and the admin can look at it and verify it by hand."""
    if not data:
        raise QualityError("This file is empty (0 bytes). If it is stored in the cloud, download it to your device first, then upload it again.")
    png, pages = None, 1
    if ext == ".pdf":
        try:
            doc = pymupdf.open(stream=data, filetype="pdf")
            pages = doc.page_count
            rect = doc[0].rect  # in points (1/72 inch)
            dpi = min(RENDER_DPI, 72 * (MAX_RENDER_PIXELS / max(rect.width * rect.height, 1)) ** 0.5)
            if dpi < MIN_RENDER_DPI:
                raise QualityError("The first page of this PDF is far too large. Upload a normal-sized PDF, JPG or PNG.")
            png = doc[0].get_pixmap(dpi=dpi).tobytes("png")
        except QualityError:
            raise
        except Exception as exc:  # noqa: BLE001 — any parser failure means an unusable file
            raise QualityError("This PDF cannot be opened. Upload a clear PDF, JPG or PNG.") from exc
    size = image_size(png or data)
    if size and size[0] * size[1] > MAX_PIXELS:
        raise QualityError("This image is too large (over 10,000 x 10,000 pixels). Upload a smaller scan or photo.")
    try:
        img = cv2.imdecode(np.frombuffer(png or data, np.uint8), cv2.IMREAD_GRAYSCALE)
        if img is None:
            raise QualityError("This file is not a readable image. Upload a clear PDF, JPG or PNG.")
        h, w = img.shape
        if w > BLUR_WIDTH:
            img = cv2.resize(img, (BLUR_WIDTH, round(h * BLUR_WIDTH / w)), interpolation=cv2.INTER_AREA)
        blur = float(cv2.Laplacian(img, cv2.CV_64F).var())
    except cv2.error as exc:  # a corrupt or half-synced file
        raise QualityError("This file is not a readable image. Upload a clear PDF, JPG or PNG.") from exc
    very_blurry = min(h, w) < MIN_SHORT_SIDE or blur < BLUR_VERY
    warning = "The scan is slightly blurry; verification may fail. Upload a sharper copy if you can." if not very_blurry and blur < BLUR_WARN else None
    return png, pages, round(blur, 1), very_blurry, warning
