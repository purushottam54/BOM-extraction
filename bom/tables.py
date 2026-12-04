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


def _compute_column_bands(
    header: dict[str, Any],
    all_headers: list[dict[str, Any]],
    page_width: float,
    med_h: float,
) -> list[tuple[str, float, float]]:
    """Return [(role, x0, x1), ...] column bands for a BOM header."""
    cells = sorted(header["cells"], key=lambda c: c["x0"])
    hy0, hy1 = header["y0"], header["y1"]

    # Find horizontal limits so side-by-side tables do not bleed into each other.
    left_limit = max(0.045 * page_width, cells[0]["x0"] - 3.0 * med_h)
    right_limit = min(0.955 * page_width, cells[-1]["x1"] + 12.0 * med_h)

    for other in all_headers:
        if other is header:
            continue
        # Only clamp against headers on roughly the same vertical band.
        if abs(other["y0"] - hy0) > 4.0 * med_h and abs(other["y1"] - hy1) > 4.0 * med_h:
            continue
        ox0 = min(c["x0"] for c in other["cells"])
        ox1 = max(c["x1"] for c in other["cells"])
        if ox1 <= cells[0]["x0"]:
            left_limit = max(left_limit, 0.5 * (ox1 + cells[0]["x0"]))
        elif ox0 >= cells[-1]["x1"]:
            right_limit = min(right_limit, 0.5 * (cells[-1]["x1"] + ox0))

    bands: list[tuple[str, float, float]] = []
    for idx, cell in enumerate(cells):
        bx0 = left_limit if idx == 0 else 0.5 * (cells[idx - 1]["x1"] + cell["x0"])
        bx1 = right_limit if idx == len(cells) - 1 else 0.5 * (cell["x1"] + cells[idx + 1]["x0"])
        bands.append((cell["role"], bx0, bx1))
    return bands


def _is_header_repeat_line(line_words: list[dict[str, Any]]) -> bool:
    """Return True if a body line is just a repeated title/continuation banner."""
    text = " ".join(w["text"] for w in line_words).upper()
    if "PARTS LIST" in text or "BILL OF MATERIALS" in text or "(CONT" in text:
        return True
    return False


def _clean_cell_value(text: str | None) -> str | None:
    """Normalize blank or dash-only cell strings to None."""
    if text is None:
        return None
    s = re.sub(r"\s+", " ", text).strip()
    if s in ("", "-", "–", "—"):
        return None
    return s


def _parse_item_scheme(item: str) -> tuple[str, int] | None:
    """Return (prefix, number) for an item token to detect continuation vs restart."""
    m = re.match(r"^([A-Z]*)(\d+)$", item.strip().upper())
    if not m:
        return None
    return m.group(1), int(m.group(2))


def _should_merge_blocks(prev_rows: list[dict[str, Any]], next_rows: list[dict[str, Any]]) -> bool:
    """Merge consecutive blocks if next_rows continues prev_rows's item numbering."""
    if not prev_rows or not next_rows:
        return False
    prev_last = _parse_item_scheme(str(prev_rows[-1]["item"] or ""))
    next_first = _parse_item_scheme(str(next_rows[0]["item"] or ""))
    if prev_last is None or next_first is None:
        return False
    p_prefix, p_num = prev_last
    n_prefix, n_num = next_first
    return p_prefix == n_prefix and n_num > p_num and n_num != 1


def extract_header_rows(
    header: dict[str, Any],
    all_headers: list[dict[str, Any]],
    words: list[dict[str, Any]],
    page_width: float,
    page_height: float,
    med_h: float,
) -> list[dict[str, Any]]:
    """Extract raw string rows for a single BOM header candidate."""
    bands = _compute_column_bands(header, all_headers, page_width, med_h)
    table_x0 = bands[0][1]
    table_x1 = bands[-1][2]
    item_band = next(b for b in bands if b[0] == "item")
    direction = header["direction"]

    # Collect candidate body words in reading direction, bounded horizontally to this table.
    body_words: list[dict[str, Any]] = []
    for w in words:
        if _is_border_grid_label(w, page_width, page_height):
            continue
        xc = (w["x0"] + w["x1"]) * 0.5
        yc = (w["y0"] + w["y1"]) * 0.5
        if not (table_x0 <= xc <= table_x1):
            continue
        if direction == "down" and yc > header["y1"] + 0.1 * med_h:
            body_words.append(w)
        elif direction == "up" and yc < header["y0"] - 0.1 * med_h:
            body_words.append(w)

    if not body_words:
        return []

    # Stop at another header in the same x-range.
    other_ys = [
        (h["y0"], h["y1"])
        for h in all_headers
        if h is not header and not (h["cells"][-1]["x1"] < table_x0 or h["cells"][0]["x0"] > table_x1)
    ]

    # Sort body words in reading order away from the header.
    body_words.sort(
        key=lambda w: ((w["y0"] + w["y1"]) * 0.5 if direction == "down" else -(w["y0"] + w["y1"]) * 0.5, w["x0"])
    )

    # Find row anchors in the item column.
    anchors: list[dict[str, Any]] = []
    for w in body_words:
        xc = (w["x0"] + w["x1"]) * 0.5
        yc = (w["y0"] + w["y1"]) * 0.5
        # Stop if we crossed into another header.
        if any(oy0 <= yc <= oy1 for oy0, oy1 in other_ys):
            break
        if item_band[1] <= xc <= item_band[2]:
            tok = w["text"].strip().upper()
            if ITEM_TOKEN_RE.match(tok):
                anchors.append(w)

    if not anchors:
        return []

    # Estimate row pitch from median spacing between consecutive anchors.
    anchor_ys = [(a["y0"] + a["y1"]) * 0.5 for a in anchors]
    spacings = [abs(anchor_ys[i + 1] - anchor_ys[i]) for i in range(len(anchor_ys) - 1)]
    row_pitch = float(statistics.median(spacings)) if spacings else 2.2 * med_h
    row_pitch = max(row_pitch, 1.2 * med_h)

    # Truncate anchors at a large vertical gap (indicates end of table / stray drawing numbers).
    max_anchor_gap = max(3.5 * row_pitch, 5.0 * med_h)
    first_gap = abs(anchor_ys[0] - (header["y1"] if direction == "down" else header["y0"]))
    if first_gap > max_anchor_gap:
        return []

    kept_anchors = [anchors[0]]
    for i in range(1, len(anchors)):
        if abs(anchor_ys[i] - anchor_ys[i - 1]) > max_anchor_gap:
            break
        kept_anchors.append(anchors[i])

    anchors = kept_anchors
    anchor_ys = [(a["y0"] + a["y1"]) * 0.5 for a in anchors]

    # Build y-bands halfway between consecutive anchors.
    header_edge = header["y1"] if direction == "down" else header["y0"]
    y_bands: list[tuple[float, float]] = []
    for i, ay in enumerate(anchor_ys):
        if direction == "down":
            y_lo = header_edge if i == 0 else 0.5 * (anchor_ys[i - 1] + ay)
            y_hi = (ay + 0.75 * row_pitch) if i == len(anchor_ys) - 1 else 0.5 * (ay + anchor_ys[i + 1])
            y_bands.append((y_lo, y_hi))
        else:
            y_hi = header_edge if i == 0 else 0.5 * (anchor_ys[i - 1] + ay)
            y_lo = (ay - 0.75 * row_pitch) if i == len(anchor_ys) - 1 else 0.5 * (ay + anchor_ys[i + 1])
            y_bands.append((y_lo, y_hi))

    # Assign every body word to its nearest anchor y-band and column x-band.
    row_cells: list[dict[str, list[dict[str, Any]]]] = [
        {role: [] for role, _, _ in bands} for _ in anchors
    ]
    for w in body_words:
        xc = (w["x0"] + w["x1"]) * 0.5
        yc = (w["y0"] + w["y1"]) * 0.5
        row_idx = None
        for idx, (y_lo, y_hi) in enumerate(y_bands):
            if y_lo <= yc <= y_hi:
                row_idx = idx
                break
        if row_idx is None:
            continue

        col_role = None
        for role, bx0, bx1 in bands:
            if bx0 <= xc <= bx1:
                col_role = role
                break
        if col_role is not None:
            row_cells[row_idx][col_role].append(w)

    # Format raw rows in reading order.
    rows: list[dict[str, Any]] = []
    for cell_map in row_cells:
        all_row_words = [w for ws in cell_map.values() for w in ws]
        if _is_header_repeat_line(all_row_words):
            continue

        def join_role(role_name: str) -> str | None:
            ws = cell_map.get(role_name, [])
            if not ws:
                return None
            ws_sorted = sorted(ws, key=lambda w: (round((w["y0"] + w["y1"]) * 0.5 / max(med_h * 0.6, 1.0)), w["x0"]))
            return _clean_cell_value(" ".join(w["text"] for w in ws_sorted))

        item_val = join_role("item")
        if item_val is None:
            continue

        extra: dict[str, Any] = {}
        for role, _, _ in bands:
            if role.startswith("extra:"):
                ek = role.split(":", 1)[1]
                ev = join_role(role)
                if ev is not None:
                    extra[ek] = ev

        rows.append({
            "item": item_val,
            "part_number": join_role("part_number"),
            "description": join_role("description"),
            "material": join_role("material"),
            "quantity": join_role("quantity"),
            "extra": extra,
        })

    return rows


def extract_page_boms(
    words: list[dict[str, Any]],
    page_width: float,
    page_height: float,
) -> list[dict[str, Any]]:
    """Extract all BOMs from a page, merging continued blocks."""
    headers = find_bom_headers(words, page_width, page_height)
    if not headers:
        return []

    med_h = median_word_height(words)
    # Order headers top-to-bottom, left-to-right.
    headers_sorted = sorted(headers, key=lambda h: (h["y0"], h["cells"][0]["x0"]))

    boms: list[dict[str, Any]] = []
    for h in headers_sorted:
        rows = extract_header_rows(h, headers_sorted, words, page_width, page_height, med_h)
        if not rows:
            continue
        if boms and _should_merge_blocks(boms[-1]["rows"], rows):
            boms[-1]["rows"].extend(rows)
        else:
            boms.append({
                "assembly": None,
                "direction": h["direction"],
                "rows": rows,
            })

    return boms
