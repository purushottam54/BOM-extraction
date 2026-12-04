"""Detect BOM table headers, column layouts, and reading direction on a page."""
from __future__ import annotations

import re
import statistics
from typing import Any

# Longest-first matching is achieved by trying larger word spans first.
HEADER_ALIASES: dict[str, str] = {
    # item
    "ITEM NO": "item",
    "FIND NO": "item",
    "S NO": "item",
    "ITEM": "item",
    "POS": "item",
    "NO": "item",
    # quantity
    "QTY REQD": "quantity",
    "QTY REQ": "quantity",
    "QUANTITY": "quantity",
    "QTY": "quantity",
    # part_number
    "PART OR IDENTIFYING NO": "part_number",
    "ARTICLE NO": "part_number",
    "PART NO": "part_number",
    "DRG NO": "part_number",
    # description
    "NOMENCLATURE OR DESCRIPTION": "description",
    "DESCRIPTION / PART NO": "description",
    "DESCRIPTION": "description",
    "DESIGNATION": "description",
    "NOMENCLATURE": "description",
    "PART NAME": "description",
    # material
    "MATL / SPEC": "material",
    "MATERIAL": "material",
    "MATL": "material",
    # extras
    "REMARKS": "extra:remarks",
    "WEIGHT": "extra:weight_kg",
    "UNIT": "extra:unit",
    "LVL": "extra:level",
    "SIZE": "extra:size",
}

# Compact (no-space) lookup handles OCR outputs that drop spaces (e.g. "PARTNAME", "DRG.NO.").
COMPACT_ALIASES: dict[str, str] = {
    k.replace(" ", ""): v for k, v in HEADER_ALIASES.items()
}

REJECT_KEYWORDS = {"DATE", "SIGN", "APPD", "HOLE", "WELD", "SHEET", "TITLE"}
ITEM_TOKEN_RE = re.compile(r"^[A-Z]?\d{1,3}[A-Z]?$")
CORE_ROLES = {"item", "part_number", "description", "quantity", "material"}


def _normalize_header_text(text: str) -> str:
    """Normalize dots, slashes, and whitespace for case-insensitive header matching."""
    s = text.upper().strip()
    s = s.replace(".", " ")
    s = re.sub(r"\s*/\s*", " / ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _lookup_header_role(raw_phrase: str) -> str | None:
    """Look up a normalized or space-collapsed header phrase."""
    norm = _normalize_header_text(raw_phrase)
    if norm in HEADER_ALIASES:
        return HEADER_ALIASES[norm]
    compact = norm.replace(" ", "")
    return COMPACT_ALIASES.get(compact)


def median_word_height(words: list[dict[str, Any]]) -> float:
    """Return median bounding-box height of words on the page."""
    heights = [w["y1"] - w["y0"] for w in words if w["y1"] > w["y0"]]
    return float(statistics.median(heights)) if heights else 10.0


def cluster_words_into_lines(words: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group words into horizontal text lines using 0.6 * median word height."""
    if not words:
        return []

    y_tol = 0.6 * median_word_height(words)
    sorted_words = sorted(words, key=lambda w: ((w["y0"] + w["y1"]) * 0.5, w["x0"]))

    lines: list[list[dict[str, Any]]] = []
    line_y_centers: list[float] = []

    for w in sorted_words:
        yc = (w["y0"] + w["y1"]) * 0.5
        if not lines or abs(yc - line_y_centers[-1]) > y_tol:
            lines.append([w])
            line_y_centers.append(yc)
        else:
            lines[-1].append(w)
            n = len(lines[-1])
            line_y_centers[-1] = ((line_y_centers[-1] * (n - 1)) + yc) / n

    for line in lines:
        line.sort(key=lambda w: w["x0"])
    return lines


def _match_header_cells(
    line: list[dict[str, Any]],
    med_h: float,
) -> list[dict[str, Any]]:
    """Match header cells left-to-right, longest phrase first, joining adjacent words."""
    cells: list[dict[str, Any]] = []
    max_join_gap = 1.2 * med_h
    i = 0
    n = len(line)

    while i < n:
        matched = None
        max_k = min(6, n - i)
        for k in range(max_k, 0, -1):
            adjacent = True
            for j in range(i, i + k - 1):
                if (line[j + 1]["x0"] - line[j]["x1"]) > max_join_gap:
                    adjacent = False
                    break
            if not adjacent:
                continue

            raw_phrase = " ".join(line[j]["text"] for j in range(i, i + k))
            role = _lookup_header_role(raw_phrase)
            if role is not None:
                matched = {
                    "role": role,
                    "text": raw_phrase,
                    "x0": min(line[j]["x0"] for j in range(i, i + k)),
                    "y0": min(line[j]["y0"] for j in range(i, i + k)),
                    "x1": max(line[j]["x1"] for j in range(i, i + k)),
                    "y1": max(line[j]["y1"] for j in range(i, i + k)),
                }
                i += k
                break

        if matched is not None:
            cells.append(matched)
        else:
            i += 1

    return cells


def _has_reject_between(
    x_left: float,
    x_right: float,
    line: list[dict[str, Any]],
) -> bool:
    """Return True if any reject keyword sits horizontally between x_left and x_right."""
    for w in line:
        wc = (w["x0"] + w["x1"]) * 0.5
        if x_left < wc < x_right:
            tokens = re.findall(r"[A-Z]+", w["text"].upper())
            if any(t in REJECT_KEYWORDS for t in tokens):
                return True
    return False


def _split_cell_groups(
    cells: list[dict[str, Any]],
    line: list[dict[str, Any]],
) -> list[list[dict[str, Any]]]:
    """Split matched cells into separate table headers on repeated core roles or reject barriers.

    Splitting when a reject keyword (e.g. DATE, APPD, SIGN) sits between two matched cells
    prevents an adjacent revision table's DESCRIPTION cell from merging into the BOM header.
    """
    if not cells:
        return []

    groups: list[list[dict[str, Any]]] = [[cells[0]]]
    seen_core: set[str] = {cells[0]["role"]} if cells[0]["role"] in CORE_ROLES else set()

    for cell in cells[1:]:
        prev = groups[-1][-1]
        role = cell["role"]
        barrier = _has_reject_between(prev["x1"], cell["x0"], line)
        if barrier or (role in CORE_ROLES and role in seen_core):
            groups.append([cell])
            seen_core = {role} if role in CORE_ROLES else set()
        else:
            groups[-1].append(cell)
            if role in CORE_ROLES:
                seen_core.add(role)

    return [g for g in groups if g]


def _group_has_reject_keyword(
    group: list[dict[str, Any]],
    line: list[dict[str, Any]],
    med_h: float,
) -> bool:
    """Return True if a reject keyword appears inside or immediately adjacent to this header group."""
    gx0 = min(c["x0"] for c in group) - 2.0 * med_h
    gx1 = max(c["x1"] for c in group) + 2.0 * med_h
    for w in line:
        wc = (w["x0"] + w["x1"]) * 0.5
        if gx0 <= wc <= gx1:
            tokens = re.findall(r"[A-Z]+", w["text"].upper())
            if any(t in REJECT_KEYWORDS for t in tokens):
                return True
    return False


def _is_border_grid_label(w: dict[str, Any], page_width: float, page_height: float) -> bool:
    """Return True for sheet border grid references (1-8, A-F) along the outer margin."""
    xc = (w["x0"] + w["x1"]) * 0.5
    yc = (w["y0"] + w["y1"]) * 0.5
    in_margin = (
        yc < 0.035 * page_height
        or yc > 0.965 * page_height
        or xc < 0.045 * page_width
        or xc > 0.955 * page_width
    )
    return in_margin and len(w["text"].strip()) <= 2


def _detect_direction(
    item_cell: dict[str, Any],
    words: list[dict[str, Any]],
    page_width: float,
    page_height: float,
    med_h: float,
) -> str:
    """Determine whether BOM rows read 'down' (below header) or 'up' (above header)."""
    x_pad = max(1.5 * med_h, 12.0)
    ix0 = item_cell["x0"] - x_pad
    ix1 = item_cell["x1"] + x_pad
    hy0 = item_cell["y0"]
    hy1 = item_cell["y1"]
    window = 12.0 * med_h

    below = 0
    above = 0
    for w in words:
        if _is_border_grid_label(w, page_width, page_height):
            continue
        xc = (w["x0"] + w["x1"]) * 0.5
        yc = (w["y0"] + w["y1"]) * 0.5
        if not (ix0 <= xc <= ix1):
            continue
        if not ITEM_TOKEN_RE.match(w["text"].strip().upper()):
            continue
        if hy1 < yc <= hy1 + window:
            below += 1
        elif hy0 - window <= yc < hy0:
            above += 1

    if above > below:
        return "up"
    return "down"


def find_bom_headers(
    words: list[dict[str, Any]],
    page_width: float,
    page_height: float,
) -> list[dict[str, Any]]:
    """Find all BOM table header candidates on a page."""
    if not words:
        return []

    med_h = median_word_height(words)
    lines = cluster_words_into_lines(words)
    headers: list[dict[str, Any]] = []

    for line in lines:
        cells = _match_header_cells(line, med_h)
        for group in _split_cell_groups(cells, line):
            if _group_has_reject_keyword(group, line, med_h):
                continue

            roles = {c["role"] for c in group}
            if "item" not in roles:
                continue
            if "description" not in roles and "part_number" not in roles:
                continue

            item_cell = next(c for c in group if c["role"] == "item")
            direction = _detect_direction(item_cell, words, page_width, page_height, med_h)

            headers.append({
                "text": " | ".join(c["text"] for c in group),
                "columns": [c["role"] for c in group],
                "cells": group,
                "direction": direction,
                "y0": min(c["y0"] for c in group),
                "y1": max(c["y1"] for c in group),
            })

    return headers
