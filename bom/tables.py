"""Detect BOM table headers, column layouts, and extract structured rows."""
from __future__ import annotations

import re
import statistics
from typing import Any

# Longest-first matching is achieved by trying larger word spans first.
HEADER_ALIASES: dict[str, str] = {
    # item
    "ITEM NUMBER": "item",
    "ITEM NO": "item",
    "FIND NO": "item",
    "SL NO": "item",
    "SR NO": "item",
    "S NO": "item",
    "POSITION": "item",
    "ITEM": "item",
    "POS": "item",
    "NO": "item",
    # quantity
    "QTY PER ASSY": "quantity",
    "QTY REQD": "quantity",
    "QTY REQ": "quantity",
    "QUANTITY": "quantity",
    "NO OFF": "quantity",
    "QTY": "quantity",
    "QUAN": "quantity",
    "REQD": "quantity",
    # part_number
    "PART OR IDENTIFYING NO": "part_number",
    "ARTICLE NUMBER": "part_number",
    "ARTICLE NO": "part_number",
    "PART NUMBER": "part_number",
    "CATALOGUE NO": "part_number",
    "CATALOG NO": "part_number",
    "STOCK NO": "part_number",
    "ITEM CODE": "part_number",
    "PART CODE": "part_number",
    "DRAWING NO": "part_number",
    "PART NO": "part_number",
    "DWG NO": "part_number",
    "DRG NO": "part_number",
    "P / N": "part_number",
    # description
    "NOMENCLATURE OR DESCRIPTION": "description",
    "DESCRIPTION / PART NO": "description",
    "ITEM DESCRIPTION": "description",
    "PART DESCRIPTION": "description",
    "DESCRIPTION": "description",
    "DESIGNATION": "description",
    "NOMENCLATURE": "description",
    "PART NAME": "description",
    # material
    "MATERIAL SPECIFICATION": "material",
    "MATERIAL SPEC": "material",
    "MATL / SPEC": "material",
    "MATL SPEC": "material",
    "MATERIAL": "material",
    "MAT'L": "material",
    "MATL": "material",
    "MAT": "material",
    # extras
    "REMARKS": "extra:remarks",
    "REMARK": "extra:remarks",
    "UNIT WT": "extra:weight_kg",
    "WEIGHT": "extra:weight_kg",
    "UNIT": "extra:unit",
    "UOM": "extra:unit",
    "LEVEL": "extra:level",
    "LVL": "extra:level",
    "SIZE": "extra:size",
}

# Compact (no-space) lookup handles OCR outputs that drop spaces (e.g. "PARTNAME", "DRG.NO.").
COMPACT_ALIASES: dict[str, str] = {
    k.replace(" ", ""): v for k, v in HEADER_ALIASES.items()
}


def _ocr_fold(s: str) -> str:
    """Fold common OCR confusions (1/I/L -> L, 0/O -> O) for header matching."""
    return s.replace("1", "L").replace("I", "L").replace("0", "O")


FOLDED_ALIASES: dict[str, str] = {
    _ocr_fold(k): v for k, v in COMPACT_ALIASES.items()
}

REJECT_KEYWORDS = {"DATE", "SIGN", "APPD", "HOLE", "WELD", "SHEET", "TITLE"}
BODY_STOP_KEYWORDS = {"REV", "DATE", "NOTES", "WELD", "HOLE"}
ITEM_TOKEN_RE = re.compile(r"^(?:[A-Z]\d{1,3}|\d{1,3})$")
CORE_ROLES = {"item", "part_number", "description", "quantity", "material"}


def _normalize_header_text(text: str) -> str:
    """Normalize dots, slashes, and whitespace for case-insensitive header matching."""
    s = text.upper().strip()
    s = s.replace(".", " ")
    s = re.sub(r"\s*/\s*", " / ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _lookup_header_role(raw_phrase: str) -> str | None:
    """Look up a normalized, space-collapsed, or OCR-folded header phrase."""
    norm = _normalize_header_text(raw_phrase)
    if norm in HEADER_ALIASES:
        return HEADER_ALIASES[norm]
    compact = norm.replace(" ", "")
    if compact in COMPACT_ALIASES:
        return COMPACT_ALIASES[compact]
    return FOLDED_ALIASES.get(_ocr_fold(compact))


def median_word_height(words: list[dict[str, Any]]) -> float:
    """Return median bounding-box height of words on the page."""
    heights = [w["y1"] - w["y0"] for w in words if w["y1"] > w["y0"]]
    return float(statistics.median(heights)) if heights else 10.0


def cluster_words_into_lines(words: list[dict[str, Any]], med_h: float | None = None) -> list[list[dict[str, Any]]]:
    """Group words into horizontal text lines using 0.6 * median word height."""
    if not words:
        return []

    if med_h is None:
        med_h = median_word_height(words)
    y_tol = 0.6 * med_h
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
    """Split matched cells into separate table headers on repeated core roles or reject barriers."""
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
    """Return True for sheet border grid references (1-8 top/bottom, A-F left/right)."""
    xc = (w["x0"] + w["x1"]) * 0.5
    yc = (w["y0"] + w["y1"]) * 0.5
    txt = w["text"].strip()
    if (yc < 0.035 * page_height or yc > 0.965 * page_height) and len(txt) <= 2:
        return True
    if (xc < 0.045 * page_width or xc > 0.955 * page_width) and len(txt) == 1 and txt.isalpha():
        return True
    return False


def _detect_direction(
    item_cell: dict[str, Any],
    words: list[dict[str, Any]],
    page_width: float,
    page_height: float,
    med_h: float,
) -> str:
    """Determine whether BOM rows read 'down' (below header) or 'up' (above header)."""
    x_pad = 1.5 * med_h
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
    lines = cluster_words_into_lines(words, med_h=med_h)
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

    # Clamp outer bands to page bounds or neighboring tables, without clipping edge columns.
    left_limit = max(0.0, cells[0]["x0"] - 3.0 * med_h)
    right_limit = min(page_width, cells[-1]["x1"] + 8.0 * med_h)

    for other in all_headers:
        if other is header:
            continue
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
    return "PARTS LIST" in text or "BILL OF MATERIALS" in text or "(CONT" in text


def _line_has_stop_keyword(line_words: list[dict[str, Any]]) -> bool:
    """Return True if a line contains a non-BOM section keyword (REV, DATE, NOTES, etc.)."""
    line_text = " ".join(w["text"] for w in line_words).upper()
    # A deleted/cancelled BOM row may mention REV (revision of deletion) and is not a revision table.
    if re.search(r"\b(?:DELETED|CANCELLED|CANCELED|OMITTED|NOT\s+USED)\b", line_text):
        return False
    if re.search(r"\bSHEET\s+\d+\s+OF\b", line_text):
        return True
    for w in line_words:
        tokens = re.findall(r"[A-Z0-9]+", w["text"].upper())
        if any(t in BODY_STOP_KEYWORDS for t in tokens):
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


def _filter_increasing_run(
    anchors: list[tuple[str, float, tuple[str, int]]],
    is_scan: bool = False,
) -> list[tuple[str, float, tuple[str, int]]]:
    """Keep the valid increasing item-number run, repairing single-row OCR digit outliers."""
    if not anchors:
        return []
    kept = [anchors[0]]
    run_prefix, prev_num = anchors[0][2]
    i = 1
    while i < len(anchors):
        tok, yc, (prefix, num) = anchors[i]
        if prefix != run_prefix:
            break
        if num > prev_num:
            kept.append((tok, yc, (prefix, num)))
            prev_num = num
            i += 1
            continue

        # Single-row OCR outlier: kept[-1] jumped ahead (e.g. 5 -> 9 -> 7 -> 8).
        if is_scan and len(kept) >= 2 and kept[-2][2][1] < num:
            next_ok = (i + 1 < len(anchors) and anchors[i + 1][2][0] == run_prefix and anchors[i + 1][2][1] > num)
            if next_ok or num == kept[-2][2][1] + 2:
                repaired_num = kept[-2][2][1] + 1
                kept[-1] = (f"{run_prefix}{repaired_num}", kept[-1][1], (run_prefix, repaired_num))
                kept.append((tok, yc, (prefix, num)))
                prev_num = num
                i += 1
                continue

        # Single-row OCR outlier: current row dropped behind (e.g. 8 -> 6 -> 10).
        if is_scan and i + 1 < len(anchors) and anchors[i + 1][2][0] == run_prefix and anchors[i + 1][2][1] > prev_num:
            repaired_num = prev_num + 1
            if repaired_num < anchors[i + 1][2][1]:
                kept.append((f"{run_prefix}{repaired_num}", yc, (run_prefix, repaired_num)))
                prev_num = repaired_num
                i += 1
                continue

        break
    return kept


def _recover_missing_anchors(
    anchors: list[tuple[str, float, tuple[str, int]]],
    header_edge: float,
    direction: str,
    row_pitch: float,
    body_lines: list[tuple[float, list[dict[str, Any]]]],
) -> list[tuple[str, float, tuple[str, int]]]:
    """Insert synthetic anchors when an item-number run has a hole (dropped OCR number)."""
    if not anchors:
        return []

    steps = [
        anchors[i + 1][2][1] - anchors[i][2][1]
        for i in range(len(anchors) - 1)
        if anchors[i + 1][2][1] > anchors[i][2][1]
    ]
    item_step = int(statistics.median(steps)) if steps else 1
    item_step = max(item_step, 1)

    def has_text_near(target_y: float) -> bool:
        return any(abs(ly - target_y) <= 0.45 * row_pitch for ly, _ in body_lines)

    recovered: list[tuple[str, float, tuple[str, int]]] = []

    # Check for a missing first item (e.g. item 1 dropped before item 2).
    first_tok, first_y, (prefix, first_num) = anchors[0]
    if first_num == 1 + item_step:
        gap = abs(first_y - header_edge)
        if gap > 1.5 * row_pitch:
            cand_y = first_y - row_pitch if direction == "down" else first_y + row_pitch
            if has_text_near(cand_y):
                recovered.append((f"{prefix}1", cand_y, (prefix, 1)))

    recovered.append(anchors[0])
    for i in range(len(anchors) - 1):
        curr_tok, curr_y, (c_pref, c_num) = anchors[i]
        next_tok, next_y, (n_pref, n_num) = anchors[i + 1]
        num_diff = n_num - c_num
        y_diff = abs(next_y - curr_y)
        if c_pref == n_pref and num_diff >= 2 * item_step and num_diff % item_step == 0:
            holes = (num_diff // item_step) - 1
            if y_diff > 1.5 * row_pitch:
                for m in range(1, holes + 1):
                    frac = m / (holes + 1)
                    syn_y = curr_y + frac * (next_y - curr_y)
                    if has_text_near(syn_y):
                        syn_num = c_num + m * item_step
                        recovered.append((f"{c_pref}{syn_num}", syn_y, (c_pref, syn_num)))
        recovered.append(anchors[i + 1])

    # Check for a trailing row after the last anchor (e.g. last item number dropped by OCR).
    last_tok, last_y, (l_pref, l_num) = recovered[-1]
    cand_y = last_y + row_pitch if direction == "down" else last_y - row_pitch
    if has_text_near(cand_y):
        # Ensure the text near cand_y is genuinely a separate row and not title-block text.
        trailing_lines = [
            ln for ly, ln in body_lines
            if 0.70 * row_pitch <= abs(ly - last_y) <= 1.45 * row_pitch
        ]
        if trailing_lines:
            trail_txt = " ".join(w["text"] for ln in trailing_lines for w in ln).upper()
            is_title_block = bool(
                re.search(
                    r"\b(?:DRAWN|CHECKED|APPROVED|TITLE|SCALE|SHEET|MASS|FINISH|MATERIAL)\b"
                    r"|\b\d{2}/\d{2}/\d{2,4}\b"
                    r"|\b\d{1,2}\s+(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)\s+\d{2,4}\b",
                    trail_txt,
                )
            )
            if not is_title_block:
                syn_num = l_num + item_step
                recovered.append((f"{l_pref}{syn_num}", cand_y, (l_pref, syn_num)))

    return recovered


def _ocr_normalize_item_token(raw_tok: str) -> str:
    """Normalize common OCR confusions (I/l/| -> 1, O -> 0) for numeric item tokens."""
    s = raw_tok.strip()
    mapped = s.replace("I", "1").replace("l", "1").replace("|", "1").replace("O", "0")
    if mapped.isdigit():
        return mapped
    return s.upper()


def extract_header_rows(
    header: dict[str, Any],
    all_headers: list[dict[str, Any]],
    words: list[dict[str, Any]],
    page_width: float,
    page_height: float,
    med_h: float,
    is_scan: bool = False,
) -> list[dict[str, Any]]:
    """Extract raw string rows for a single BOM header candidate."""
    bands = _compute_column_bands(header, all_headers, page_width, med_h)
    table_x0 = bands[0][1]
    table_x1 = bands[-1][2]
    item_band = next(b for b in bands if b[0] == "item")
    direction = header["direction"]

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

    other_ys = [
        (h["y0"], h["y1"])
        for h in all_headers
        if h is not header
        and not (
            h["cells"][-1]["x1"] < header["cells"][0]["x0"]
            or h["cells"][0]["x0"] > header["cells"][-1]["x1"]
        )
    ]

    # Cluster into horizontal lines and order in reading direction away from header.
    lines = cluster_words_into_lines(body_words, med_h=med_h)
    line_items = [
        (sum((w["y0"] + w["y1"]) * 0.5 for w in ln) / len(ln), ln)
        for ln in lines
    ]
    line_items.sort(key=lambda pair: pair[0] if direction == "down" else -pair[0])

    # Stop at another header or a stop-keyword line (REV, DATE, NOTES, WELD, HOLE, SHEET).
    stopped_lines: list[tuple[float, list[dict[str, Any]]]] = []
    for ly, ln in line_items:
        if any(oy0 <= ly <= oy1 for oy0, oy1 in other_ys):
            break
        if _line_has_stop_keyword(ln):
            break
        stopped_lines.append((ly, ln))

    if not stopped_lines:
        return []

    # Collect initial anchor candidates from the item column.
    raw_anchors: list[tuple[str, float, tuple[str, int]]] = []
    for ly, ln in stopped_lines:
        for w in ln:
            xc = (w["x0"] + w["x1"]) * 0.5
            if item_band[1] <= xc <= item_band[2]:
                raw_txt = w["text"].strip()
                tok = _ocr_normalize_item_token(raw_txt) if is_scan else raw_txt.upper()
                if ITEM_TOKEN_RE.match(tok):
                    parsed = _parse_item_scheme(tok)
                    if parsed is not None:
                        raw_anchors.append((tok if is_scan else raw_txt, ly, parsed))
                        break

    raw_anchors = _filter_increasing_run(raw_anchors, is_scan=is_scan)
    if not raw_anchors:
        return []

    # Estimate row pitch from consecutive anchors (normalizing by item step if a hole exists).
    spacings = []
    for i in range(len(raw_anchors) - 1):
        y_diff = abs(raw_anchors[i + 1][1] - raw_anchors[i][1])
        n_diff = max(1, raw_anchors[i + 1][2][1] - raw_anchors[i][2][1])
        spacings.append(y_diff / n_diff if n_diff <= 3 else y_diff)
    row_pitch = float(statistics.median(spacings)) if spacings else 2.0 * med_h
    row_pitch = max(row_pitch, 1.2 * med_h)

    # Stop at a vertical line-to-line gap larger than 2x the median row pitch.
    header_edge = header["y1"] if direction == "down" else header["y0"]
    max_line_gap = max(2.0 * row_pitch, 2.5 * med_h)
    valid_lines: list[tuple[float, list[dict[str, Any]]]] = []
    prev_y = header_edge
    for ly, ln in stopped_lines:
        if abs(ly - prev_y) > max_line_gap:
            break
        valid_lines.append((ly, ln))
        prev_y = ly

    if not valid_lines:
        return []

    # --- CLAUDE'S BALLOON CHECK EDIT 1: Add bbox to header ---
    last_y = valid_lines[-1][0]
    pad = max(med_h, 0.75 * row_pitch)
    header["bbox"] = (table_x0, min(header_edge, last_y) - pad,
                      table_x1, max(header_edge, last_y) + pad)
    # ---------------------------------------------------------

    max_valid_dist = abs(valid_lines[-1][0] - header_edge) + 0.5 * med_h
    raw_anchors = [a for a in raw_anchors if abs(a[1] - header_edge) <= max_valid_dist]
    if not raw_anchors:
        return []

    anchors = _recover_missing_anchors(raw_anchors, header_edge, direction, row_pitch, valid_lines)
    anchor_ys = [a[1] for a in anchors]

    # Build y-bands halfway between consecutive anchors.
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

    # Assign words from valid_lines to their nearest anchor y-band and column x-band.
    row_cells: list[dict[str, list[dict[str, Any]]]] = [
        {role: [] for role, _, _ in bands} for _ in anchors
    ]
    for _ly, ln in valid_lines:
        for w in ln:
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
            if col_role is not None and col_role != "item":
                row_cells[row_idx][col_role].append(w)

    rows: list[dict[str, Any]] = []
    for (item_tok, _ay, _parsed), cell_map in zip(anchors, row_cells):
        all_row_words = [w for ws in cell_map.values() for w in ws]
        if _is_header_repeat_line(all_row_words):
            continue

        def join_role(role_name: str) -> str | None:
            ws = cell_map.get(role_name, [])
            if not ws:
                return None
            ws_sorted = sorted(
                ws,
                key=lambda w: (round((w["y0"] + w["y1"]) * 0.5 / max(med_h * 0.6, 1.0)), w["x0"]),
            )
            return _clean_cell_value(" ".join(w["text"] for w in ws_sorted))

        desc_val = join_role("description")
        qty_val = join_role("quantity")
        if desc_val is None and qty_val is None:
            continue

        extra: dict[str, Any] = {}
        for role, _, _ in bands:
            if role.startswith("extra:"):
                ek = role.split(":", 1)[1]
                ev = join_role(role)
                if ev is not None:
                    extra[ek] = ev

        rows.append({
            "item": item_tok,
            "part_number": join_role("part_number"),
            "description": desc_val,
            "material": join_role("material"),
            "quantity": qty_val,
            "extra": extra,
        })

    return rows


def get_header_crop_regions(
    headers: list[dict[str, Any]],
    page_width: float,
    page_height: float,
    med_h: float,
) -> list[tuple[float, float, float, float]]:
    """Return (x0, y0, x1, y1) PDF-point bounding boxes around each detected BOM header."""
    regions: list[tuple[float, float, float, float]] = []
    for h in headers:
        bands = _compute_column_bands(h, headers, page_width, med_h)
        rx0 = max(0.0, bands[0][1] - 2.0 * med_h)
        rx1 = min(page_width, bands[-1][2] + 2.0 * med_h)
        if h["direction"] == "down":
            ry0 = max(0.0, h["y0"] - 2.0 * med_h)
            ry1 = page_height
        else:
            ry0 = 0.0
            ry1 = min(page_height, h["y1"] + 2.0 * med_h)
        regions.append((rx0, ry0, rx1, ry1))
    return regions


def extract_page_boms(
    words: list[dict[str, Any]],
    page_width: float,
    page_height: float,
    is_scan: bool = False,
) -> list[dict[str, Any]]:
    """Extract all BOMs from a page, merging continued blocks."""
    headers = find_bom_headers(words, page_width, page_height)
    if not headers:
        return []

    med_h = median_word_height(words)
    headers_sorted = sorted(headers, key=lambda h: (h["y0"], h["cells"][0]["x0"]))

    boms: list[dict[str, Any]] = []
    for h in headers_sorted:
        rows = extract_header_rows(h, headers_sorted, words, page_width, page_height, med_h, is_scan=is_scan)
        if not rows:
            continue
            
        # --- CLAUDE'S BALLOON CHECK EDIT 2: Add bboxes to boms ---
        if boms and _should_merge_blocks(boms[-1]["rows"], rows):
            boms[-1]["rows"].extend(rows)
            boms[-1]["bboxes"].append(h.get("bbox"))
        else:
            boms.append({
                "assembly": None,
                "direction": h["direction"],
                "rows": rows,
                "bboxes": [h.get("bbox")],
            })
        # ---------------------------------------------------------

    return boms