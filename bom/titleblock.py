"""Find the drawing number in the title block (used as each BOM's assembly)."""
from __future__ import annotations

import re
from typing import Any

from bom.tables import cluster_words_into_lines, median_word_height

# Label spellings, compared with letters only so "DRG. NO." and "DRAWINGNO" both match.
_LABELS = {"DRAWINGNO", "DRAWINGNUMBER", "DWGNO", "DWGNUMBER", "DRGNO", "DRGNUMBER"}
_NUMBER_RE = re.compile(r"^[A-Z0-9]+(?:[-_/.][A-Z0-9]+)+$")
_DATE_RE = re.compile(r"^\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}$")


def _letters(text: str) -> str:
    return re.sub(r"[^A-Z]", "", text.upper())


def _looks_like_drawing_number(text: str) -> bool:
    t = text.strip().upper().strip(".,;:")
    return (
        len(t) >= 3
        and any(c.isdigit() for c in t)
        and bool(_NUMBER_RE.match(t))
        and not _DATE_RE.match(t)
    )


def _find_labels(words: list[dict[str, Any]], med_h: float) -> list[dict[str, float]]:
    """Find every 'DRAWING NO.'-style label (one or two adjacent words)."""
    labels = []
    for line in cluster_words_into_lines(words, med_h):
        for i in range(len(line)):
            for span in (1, 2):
                chunk = line[i:i + span]
                if len(chunk) < span:
                    continue
                if _letters("".join(w["text"] for w in chunk)) in _LABELS:
                    labels.append({
                        "x0": chunk[0]["x0"], "x1": chunk[-1]["x1"],
                        "y0": min(w["y0"] for w in chunk),
                        "y1": max(w["y1"] for w in chunk),
                    })
                    break
    return labels


def find_drawing_number(words: list[dict[str, Any]], page_width: float, page_height: float) -> str | None:
    """Return the drawing number next to the bottom-right-most 'DRAWING NO.' label."""
    if not words:
        return None
    med_h = median_word_height(words)
    labels = _find_labels(words, med_h)
    if not labels:
        return None
    # The title block sits bottom-right, which separates it from a drawing-list column header.
    label = max(labels, key=lambda l: l["y0"] / page_height + l["x0"] / page_width)

    best, best_dist = None, None
    for w in words:
        if not _looks_like_drawing_number(w["text"]):
            continue
        yc = (w["y0"] + w["y1"]) * 0.5
        below = (label["y1"] - 0.3 * med_h <= w["y0"] <= label["y1"] + 8 * med_h
                 and label["x0"] - 3 * med_h <= w["x0"] <= label["x1"] + 25 * med_h)
        right = (abs(yc - (label["y0"] + label["y1"]) * 0.5) <= 0.7 * med_h
                 and 0 <= w["x0"] - label["x1"] <= 25 * med_h)
        if not (below or right):
            continue
        dist = (w["x0"] - label["x0"]) ** 2 + (w["y0"] - label["y1"]) ** 2
        if best_dist is None or dist < best_dist:
            best, best_dist = w["text"].strip().strip(".,;:"), dist
    return best