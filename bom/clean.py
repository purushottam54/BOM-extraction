"""Clean and normalize extracted BOM rows (deleted rows, dittos, quantities, OCR fixes)."""
from __future__ import annotations

import copy
import re
from typing import Any

import wordninja

_LONG_ALPHA = re.compile(r"[A-Za-z]{8,}")
# Common drawing words OCR tends to glue on the end of a name (ASSY, SET, KIT).
_TRAILING = re.compile(r"(?<=[A-Za-z]{4})(ASSY|SET|KIT)\b", re.IGNORECASE)

def split_glued_words(text: str) -> str:
    """Re-insert spaces OCR dropped, e.g. BASEPLATE -> BASE PLATE (scan pages only)."""
    if not text:
        return text
    text = _TRAILING.sub(r" \1", text)

    def fix(m: re.Match) -> str:
        word = m.group(0)
        parts = wordninja.split(word.lower())
        if len(parts) < 2 or any(len(p) < 3 for p in parts):
            return word          # unsure, so leave it alone
        out, i = [], 0
        for p in parts:          # keep the original letter case
            out.append(word[i:i + len(p)])
            i += len(p)
        return " ".join(out)

    return _LONG_ALPHA.sub(fix, text)

DELETED_RE = re.compile(
    r"\b(?:DELETED|CANCELLED|CANCELED|OMITTED|NOT\s+USED)\b|\(\s*DELETED\s*\)",
    re.IGNORECASE,
)
DITTO_RE = re.compile(
    r'^["\u201c\u201d\u2033\']+$|^-{1,2}\s*(?:DO|D0|O0|0O|OA|0A|OD)\s*\.?\s*-{1,2}$|^DO\.$',
    re.IGNORECASE,
)
# Matches a trailing part-number code in stacked "description / part no." cells.
STACKED_PN_RE = re.compile(
    r"^(?P<desc>.+?)\s+(?P<pn>(?:[A-Z]{1,5}-\d[\d-]*|\d{2,4}-\d{4,}))$",
    re.IGNORECASE,
)
QTY_NUM_UNIT_RE = re.compile(r"^(\d+(?:[.,]\d+)?)\s*([A-Za-z]+)?$")


def fix_ocr_text(text: str) -> str:
    """Fix common OCR artifacts on scanned pages (speckle dots, Ø read as 0/O, missing comma space)."""
    s = text.replace("·", "").strip()
    # Insert a space after a comma between letters ("Grease,lithium" -> "Grease, lithium"), not in numbers ("5,77").
    s = re.sub(r"(?<=[A-Za-z]),(?=[A-Za-z])", ", ", s)
    # Replace leading 0/O before 2-3 digits in diameter dimensions (e.g. 040x210 -> Ø40x210).
    s = re.sub(r"\b[0O](\d{2,3})(?=[x×])", r"Ø\1", s)
    s = re.sub(r"(?<=[x×])[0O](\d{2,3})(?=[x×]|\b|$)", r"Ø\1", s)
    # Strip trailing speckle period on non-sentence uppercase/alphanumeric tokens.
    if s.endswith(".") and not s.endswith(".."):
        stem = s[:-1]
        if stem and stem[-1].isalnum() and not re.search(r"\b(?:NO|DRG|POS|REF|ETC|INC)\.$", s, re.I):
            s = stem
    return re.sub(r"\s+", " ", s).strip()


def _clean_nullable_str(val: Any, is_scan: bool) -> str | None:
    """Normalize blank or dash-only strings to None, applying OCR fixes on scans."""
    if val is None:
        return None
    s = re.sub(r"\s+", " ", str(val)).strip()
    if is_scan:
        s = fix_ocr_text(s)
    if s in ("", "-", "–", "—"):
        return None
    return s


def _is_deleted_row(row: dict[str, Any]) -> bool:
    """Return True if the row marks a deleted/cancelled/omitted/not-used item."""
    for field in ("description", "part_number", "material"):
        val = row.get(field)
        if val and DELETED_RE.search(str(val)):
            return True
    remarks = (row.get("extra") or {}).get("remarks")
    if remarks and DELETED_RE.search(str(remarks)):
        return True
    return False


def _is_ditto(val: Any) -> bool:
    """Return True if a cell value is a ditto mark referring to the row above."""
    if not isinstance(val, str):
        return False
    return bool(DITTO_RE.match(val.strip()))


def _parse_number(raw: str) -> int | float | None:
    """Parse a numeric string with either '.' or ',' decimal separator."""
    s = raw.replace(",", ".").strip()
    try:
        num = float(s)
    except ValueError:
        return None
    if num.is_integer():
        return int(num)
    return num


def _clean_quantity(raw_qty: Any, extra: dict[str, Any], is_scan: bool) -> int | float | str | None:
    """Normalize quantity to int/float or 'AR'/'REF', extracting inline units to extra.unit."""
    if raw_qty is None:
        return None
    if isinstance(raw_qty, (int, float)):
        return raw_qty

    s = re.sub(r"\s+", " ", str(raw_qty)).strip()
    if is_scan:
        s = s.replace("·", "").strip()
        # Scanned table borders sometimes leave a leading dot before integer quantities (e.g. ".16").
        if re.match(r"^\.\d+$", s):
            s = s[1:]
    if s in ("", "-", "–", "—"):
        return None

    upper = s.upper()
    if upper in ("AR", "A/R", "AS REQ", "AS REQD", "AS REQUIRED"):
        return "AR"
    if upper in ("REF", "REF.", "REFERENCE"):
        return "REF"

    m = QTY_NUM_UNIT_RE.match(s)
    if m:
        num = _parse_number(m.group(1))
        unit = m.group(2)
        if unit and "unit" not in extra:
            extra["unit"] = unit.upper()
        return num

    return s


def _split_stacked_desc_pn(desc: str | None, pn: str | None) -> tuple[str | None, str | None]:
    """Split a stacked 'description / part_number' cell when part_number is empty."""
    if pn is not None or not desc:
        return desc, pn
    m = STACKED_PN_RE.match(desc.strip())
    if m:
        return m.group("desc").strip(), m.group("pn").strip()
    return desc, pn


def clean_bom_rows(rows: list[dict[str, Any]], is_scan: bool = False) -> list[dict[str, Any]]:
    """Clean a list of raw BOM rows: drop deleted, resolve dittos, normalize types."""
    cleaned_rows: list[dict[str, Any]] = []
    prev_resolved: dict[str, Any] | None = None

    for raw in rows:
        row = copy.deepcopy(raw)
        if _is_deleted_row(row):
            continue

        item = _clean_nullable_str(row.get("item"), is_scan=False)
        if item is None:
            continue
        # Keep item exactly as printed, only stripping stray whitespace.
        item = str(raw["item"]).strip()

        part_number = _clean_nullable_str(row.get("part_number"), is_scan=is_scan)
        description = _clean_nullable_str(row.get("description"), is_scan=is_scan)
        material = _clean_nullable_str(row.get("material"), is_scan=is_scan)

        # --- CLAUDE'S FIX: Apply wordninja splitting ONLY on scans ---
        if is_scan:
            if part_number:
                part_number = split_glued_words(part_number)
            if description:
                description = split_glued_words(description)
            if material:
                material = split_glued_words(material)

        extra: dict[str, Any] = {}
        for ek, ev in (row.get("extra") or {}).items():
            cev = _clean_nullable_str(ev, is_scan=is_scan)
            if cev is None:
                continue
            if ek == "level":
                lvl = _parse_number(cev)
                extra[ek] = int(lvl) if isinstance(lvl, (int, float)) else cev
            elif ek == "weight_kg":
                wt = _parse_number(cev)
                extra[ek] = float(wt) if isinstance(wt, (int, float)) else cev
            else:
                extra[ek] = cev

        # Resolve ditto marks against the previous kept row.
        if prev_resolved is not None:
            if _is_ditto(part_number):
                part_number = prev_resolved["part_number"]
            if _is_ditto(description):
                description = prev_resolved["description"]
            if _is_ditto(material):
                material = prev_resolved["material"]
            for ek, ev in list(extra.items()):
                if _is_ditto(ev) and ek in prev_resolved["extra"]:
                    extra[ek] = prev_resolved["extra"][ek]

        description, part_number = _split_stacked_desc_pn(description, part_number)

        raw_qty = row.get("quantity")
        if prev_resolved is not None and _is_ditto(raw_qty):
            quantity = prev_resolved["quantity"]
        else:
            quantity = _clean_quantity(raw_qty, extra, is_scan=is_scan)

        resolved = {
            "item": item,
            "part_number": part_number,
            "description": description,
            "material": material,
            "quantity": quantity,
            "extra": extra,
        }
        cleaned_rows.append(resolved)
        prev_resolved = resolved

    return cleaned_rows