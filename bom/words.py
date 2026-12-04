"""Extract positioned words from both vector-text and scanned PDF pages.

All coordinates are returned in PDF points with origin at the top-left of the page.
"""
from __future__ import annotations

from typing import Any

import cv2
import numpy as np
import pymupdf
from rapidocr_onnxruntime import RapidOCR

# Pages with fewer than this many words in the PDF text layer are treated as scans.
SCAN_WORD_THRESHOLD = 15
SCAN_RENDER_DPI = 300
MAX_SKEW_DEGREES = 10.0

_ocr_engine: RapidOCR | None = None


def _get_ocr_engine() -> RapidOCR:
    """Lazily initialize RapidOCR once so ONNX models are not reloaded per page."""
    global _ocr_engine
    if _ocr_engine is None:
        _ocr_engine = RapidOCR()
    return _ocr_engine


def is_scan_page(page: pymupdf.Page) -> bool:
    """Return True when the page has too few text-layer words and requires OCR."""
    return len(page.get_text("words")) < SCAN_WORD_THRESHOLD


def _render_page_bgr(page: pymupdf.Page, dpi: int = SCAN_RENDER_DPI) -> tuple[np.ndarray, float]:
    """Render a PDF page to a BGR numpy image and return (image, points_to_pixels_scale)."""
    pix = page.get_pixmap(dpi=dpi, alpha=False)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    if pix.n == 3:
        bgr = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
    else:
        bgr = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    # Use actual rendered width / PDF point width to avoid rounding drift.
    scale = pix.width / page.rect.width
    return bgr, scale


def estimate_skew_angle(bgr: np.ndarray) -> float:
    """Estimate small page skew angle (in degrees) from long horizontal/vertical lines.

    Positive return value means the image is tilted counter-clockwise and should be
    rotated clockwise (or vice versa via cv2.getRotationMatrix2D).
    """
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    # Invert binary image so dark drawing lines become foreground.
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    min_len = max(60, int(min(bgr.shape[:2]) * 0.08))
    lines = cv2.HoughLinesP(
        binary,
        rho=1,
        theta=np.pi / 1800,
        threshold=100,
        minLineLength=min_len,
        maxLineGap=10,
    )
    if lines is None:
        return 0.0

    angles: list[float] = []
    for x1, y1, x2, y2 in lines.reshape(-1, 4):
        dx = x2 - x1
        dy = y2 - y1
        if dx == 0 and dy == 0:
            continue
        angle = float(np.degrees(np.arctan2(dy, dx)))
        # Fold angle to [-45, 45] so both horizontal and vertical lines contribute.
        while angle <= -45.0:
            angle += 90.0
        while angle > 45.0:
            angle -= 90.0
        if abs(angle) <= MAX_SKEW_DEGREES:
            angles.append(angle)

    if not angles:
        return 0.0
    return float(np.median(angles))


def deskew_image(bgr: np.ndarray) -> np.ndarray:
    """Rotate a scanned page image level if a measurable skew is detected."""
    angle = estimate_skew_angle(bgr)
    if abs(angle) < 0.05:
        return bgr
    h, w = bgr.shape[:2]
    center = (w / 2.0, h / 2.0)
    # OpenCV positive angle rotates counter-clockwise; negate to undo clockwise/CCW tilt.
    mat = cv2.getRotationMatrix2D(center, angle, 1.0)
    return cv2.warpAffine(
        bgr,
        mat,
        (w, h),
        flags=cv2.INTER_CUBIC,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(255, 255, 255),
    )


def _extract_text_layer_words(page: pymupdf.Page) -> list[dict[str, Any]]:
    """Extract words directly from the PDF text layer in PDF points."""
    words = []
    for x0, y0, x1, y1, text, *_ in page.get_text("words"):
        cleaned = text.strip()
        if cleaned:
            words.append({
                "text": cleaned,
                "x0": float(x0),
                "y0": float(y0),
                "x1": float(x1),
                "y1": float(y1),
            })
    return words


def _extract_ocr_words(page: pymupdf.Page) -> list[dict[str, Any]]:
    """Render, deskew, and OCR a scanned page, converting boxes back to PDF points."""
    bgr, scale = _render_page_bgr(page, dpi=SCAN_RENDER_DPI)
    level_bgr = deskew_image(bgr)

    ocr = _get_ocr_engine()
    result, _ = ocr(level_bgr)
    if not result:
        return []

    words: list[dict[str, Any]] = []
    for item in result:
        box, text, _score = item
        cleaned = str(text).strip()
        if not cleaned:
            continue
        xs = [pt[0] for pt in box]
        ys = [pt[1] for pt in box]
        words.append({
            "text": cleaned,
            "x0": float(min(xs) / scale),
            "y0": float(min(ys) / scale),
            "x1": float(max(xs) / scale),
            "y1": float(max(ys) / scale),
        })
    return words


def get_page_words(page: pymupdf.Page) -> list[dict[str, Any]]:
    """Return words with bounding boxes {text, x0, y0, x1, y1} in PDF points (top-left origin)."""
    if is_scan_page(page):
        return _extract_ocr_words(page)
    return _extract_text_layer_words(page)
