"""Extract positioned words from both vector-text and scanned PDF pages.

All coordinates are returned in PDF points with origin at the top-left of the page.
"""
from __future__ import annotations

import statistics
from typing import Any

import cv2
import numpy as np
import pymupdf
from rapidocr_onnxruntime import RapidOCR

# Pages with fewer than this many words in the PDF text layer are treated as scans.
SCAN_WORD_THRESHOLD = 15
SCAN_RENDER_DPI = 300
MAX_SKEW_DEGREES = 10.0
# Keep 300-DPI pages fast in pass 1, then re-OCR cropped table regions at full resolution.
OCR_MAX_SIDE_LEN = 2500

# --- Claude's Fix 1: Constants for word splitting ---
SPACE_GAP_RATIO = 0.45   # gap wider than this x median char width = a space
PUNCT_GAP_RATIO = 1.2    # next to "-" or ".": only a much wider gap splits

_ocr_engine: RapidOCR | None = None
_crop_engine: RapidOCR | None = None


def _get_ocr_engine() -> RapidOCR:
    """Lazily initialize RapidOCR once so ONNX models are not reloaded per page."""
    global _ocr_engine
    if _ocr_engine is None:
        _ocr_engine = RapidOCR(max_side_len=OCR_MAX_SIDE_LEN)
    return _ocr_engine

# --- Claude's Fix 3: Crop engine with higher resolution limit ---
def _get_crop_engine() -> RapidOCR:
    global _crop_engine
    if _crop_engine is None:
        _crop_engine = RapidOCR(max_side_len=6000)
    return _crop_engine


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

    min_len = max(1, int(min(bgr.shape[:2]) * 0.08))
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


def _split_ocr_item_into_words(
    item: tuple[Any, ...],
    scale: float,
) -> list[dict[str, Any]]:
    """Split a RapidOCR line item into word boxes using per-character x-gaps."""
    box, text, _score = item[:3]
    cleaned = str(text).strip()
    if not cleaned:
        return []

    # Use character boxes when available (return_word_box=True) to recover spaces.
    if len(item) >= 5 and item[3] and item[4] and len(item[3]) == len(item[4]):
        # Keep ditto tokens like "-DO-" or "- DO -" intact as a single word.
        compact = cleaned.replace(" ", "").upper()
        if compact in ("-DO-", "-D0-", "-OA-", "-O0-", "-0O-", "-OD-", "DO.", "''"):
            xs = [pt[0] for pt in box]
            ys = [pt[1] for pt in box]
            return [{
                "text": cleaned,
                "x0": float(min(xs) / scale),
                "y0": float(min(ys) / scale),
                "x1": float(max(xs) / scale),
                "y1": float(max(ys) / scale),
            }]

        char_boxes = item[3]
        chars = item[4]
        char_widths = [
            max(pt[0] for pt in cb) - min(pt[0] for pt in cb)
            for cb, ch in zip(char_boxes, chars)
            if ch != " "
        ]
        line_ys = [pt[1] for pt in box]
        line_h = max(line_ys) - min(line_ys)
        med_char_w = float(statistics.median(char_widths)) if char_widths else 0.5 * line_h
        
        # --- Claude's Fix 1: Replaced gap threshold and punctuation logic ---
        gap_thresh = SPACE_GAP_RATIO * med_char_w

        groups: list[tuple[list[str], list[Any]]] = [([], [])]
        for idx, (cbox, ch) in enumerate(zip(char_boxes, chars)):
            if ch == " ":
                if groups[-1][0]:
                    groups.append(([], []))
                continue
            if idx > 0 and groups[-1][0]:
                prev_ch = chars[idx - 1]
                prev_x1 = max(pt[0] for pt in char_boxes[idx - 1])
                curr_x0 = min(pt[0] for pt in cbox)
                near_punct = prev_ch in ("-", ".") or ch in ("-", ".")
                limit = PUNCT_GAP_RATIO * med_char_w if near_punct else gap_thresh
                if (curr_x0 - prev_x1) > limit:
                    groups.append(([], []))
            groups[-1][0].append(ch)
            groups[-1][1].append(cbox)

        out: list[dict[str, Any]] = []
        for g_chars, g_boxes in groups:
            word_txt = "".join(g_chars).strip()
            if not word_txt:
                continue
            xs = [pt[0] for cb in g_boxes for pt in cb]
            ys = [pt[1] for cb in g_boxes for pt in cb]
            out.append({
                "text": word_txt,
                "x0": float(min(xs) / scale),
                "y0": float(min(ys) / scale),
                "x1": float(max(xs) / scale),
                "y1": float(max(ys) / scale),
            })
        if out:
            return out

    xs = [pt[0] for pt in box]
    ys = [pt[1] for pt in box]
    return [{
        "text": cleaned,
        "x0": float(min(xs) / scale),
        "y0": float(min(ys) / scale),
        "x1": float(max(xs) / scale),
        "y1": float(max(ys) / scale),
    }]


def _extract_ocr_words(page: pymupdf.Page) -> list[dict[str, Any]]:
    """Render, deskew, and OCR a scanned page, converting boxes back to PDF points."""
    bgr, scale = _render_page_bgr(page, dpi=SCAN_RENDER_DPI)
    level_bgr = deskew_image(bgr)

    ocr = _get_ocr_engine()
    result, _ = ocr(level_bgr, return_word_box=True)
    if not result:
        return []

    words: list[dict[str, Any]] = []
    for item in result:
        words.extend(_split_ocr_item_into_words(item, scale))
    return words


def get_page_words(page: pymupdf.Page) -> list[dict[str, Any]]:
    """Return words with bounding boxes {text, x0, y0, x1, y1} in PDF points (top-left origin)."""
    if is_scan_page(page):
        return _extract_ocr_words(page)
    return _extract_text_layer_words(page)


def refine_scan_words_for_regions(
    page: pymupdf.Page,
    base_words: list[dict[str, Any]],
    regions: list[tuple[float, float, float, float]],
) -> list[dict[str, Any]]:
    """Two-pass OCR: re-OCR each detected table crop at full 300 DPI without downscaling."""
    if not regions:
        return base_words

    bgr, scale = _render_page_bgr(page, dpi=SCAN_RENDER_DPI)
    level_bgr = deskew_image(bgr)
    h_px, w_px = level_bgr.shape[:2]
    
    # --- Claude's Fix 3: Use the high-res crop engine here ---
    ocr = _get_crop_engine()

    refined = [
        w for w in base_words
        if not any(
            rx0 <= (w["x0"] + w["x1"]) * 0.5 <= rx1 and ry0 <= (w["y0"] + w["y1"]) * 0.5 <= ry1
            for rx0, ry0, rx1, ry1 in regions
        )
    ]

    for rx0, ry0, rx1, ry1 in regions:
        px0 = max(0, int(rx0 * scale))
        py0 = max(0, int(ry0 * scale))
        px1 = min(w_px, int(rx1 * scale))
        py1 = min(h_px, int(ry1 * scale))
        if px1 <= px0 or py1 <= py0:
            continue
        crop = level_bgr[py0:py1, px0:px1]
        res, _ = ocr(crop, return_word_box=True)
        if not res:
            continue
        off_x = px0 / scale
        off_y = py0 / scale
        for item in res:
            for w in _split_ocr_item_into_words(item, scale):
                w["x0"] += off_x
                w["x1"] += off_x
                w["y0"] += off_y
                w["y1"] += off_y
                refined.append(w)

    return refined