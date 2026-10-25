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
BLUR_REJECT = 40.0
BLUR_WARN = 100.0
BLUR_WIDTH = 1200  # measure blur at a fixed width so big and small scans compare fairly


class QualityError(ValueError):
    """The file cannot be used; the message is shown to the student."""


def analyse(data: bytes, ext: str) -> tuple[bytes | None, int, float, str | None]:
    """Returns (rendered PNG for PDFs else None, page count, blur score, warning or None)."""
    png, pages = None, 1
    if ext == ".pdf":
        try:
            doc = pymupdf.open(stream=data, filetype="pdf")
            pages = doc.page_count
            png = doc[0].get_pixmap(dpi=RENDER_DPI).tobytes("png")
        except Exception as exc:  # noqa: BLE001 — any parser failure means an unusable file
            raise QualityError("This PDF cannot be opened. Upload a clear PDF, JPG or PNG.") from exc
    img = cv2.imdecode(np.frombuffer(png or data, np.uint8), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise QualityError("This file is not a readable image. Upload a clear PDF, JPG or PNG.")
    h, w = img.shape
    if min(h, w) < MIN_SHORT_SIDE:
        raise QualityError(f"The image is too small ({w}x{h}px). Scan or photograph the document at a higher resolution.")
    if w > BLUR_WIDTH:
        img = cv2.resize(img, (BLUR_WIDTH, round(h * BLUR_WIDTH / w)), interpolation=cv2.INTER_AREA)
    blur = float(cv2.Laplacian(img, cv2.CV_64F).var())
    if blur < BLUR_REJECT:
        raise QualityError("The document is too blurry to read. Retake the photo in good light, holding the camera steady.")
    warning = "The scan is slightly blurry; verification may fail. Upload a sharper copy if you can." if blur < BLUR_WARN else None
    return png, pages, round(blur, 1), warning
