"""Stretch: compare balloon numbers on the drawing with the BOM item numbers."""
from __future__ import annotations

from typing import Any

from bom.tables import ITEM_TOKEN_RE, _is_border_grid_label, _parse_item_scheme, median_word_height


def _inside(w: dict[str, Any], boxes: list[tuple]) -> bool:
    xc, yc = (w["x0"] + w["x1"]) * 0.5, (w["y0"] + w["y1"]) * 0.5
    return any(x0 <= xc <= x1 and y0 <= yc <= y1 for x0, y0, x1, y1 in boxes)


def find_balloon_tokens(words, page_w, page_h, prefixes, bom_boxes) -> set[str]:
    """Item-like numbers that sit alone on the drawing (no text word close by on their line)."""
    med_h = median_word_height(words)
    reach = 4.0 * med_h
    found = set()
    for w in words:
        tok = w["text"].strip().upper()
        parsed = _parse_item_scheme(tok) if ITEM_TOKEN_RE.match(tok) else None
        if parsed is None or parsed[0] not in prefixes:
            continue
        if _is_border_grid_label(w, page_w, page_h) or _inside(w, bom_boxes):
            continue
        yc = (w["y0"] + w["y1"]) * 0.5
        crowded = False
        for o in words:
            if o is w or abs((o["y0"] + o["y1"]) * 0.5 - yc) > 0.6 * med_h:
                continue
            gap = max(o["x0"] - w["x1"], w["x0"] - o["x1"])
            if gap <= reach and not ITEM_TOKEN_RE.match(o["text"].strip().upper()):
                crowded = True
                break
        if not crowded:
            found.add(tok)
    return found


def balloon_check(words, page_w, page_h, boms, bom_boxes) -> dict[str, list[str]]:
    items = {str(r["item"]).strip().upper() for b in boms for r in b["rows"]}
    prefixes = {p[0] for p in map(_parse_item_scheme, items) if p}
    balloons = find_balloon_tokens(words, page_w, page_h, prefixes, bom_boxes)
    order = lambda s: _parse_item_scheme(s) or (s, 0)
    return {
        "rows_without_balloon": sorted(items - balloons, key=order),
        "balloons_without_row": sorted(balloons - items, key=order),
    }