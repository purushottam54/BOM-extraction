"""Compare OCR scan-path extraction against text-layer extraction on text-layer BOM pages."""
from __future__ import annotations

import sys
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "analyzer-tensor-bom-challenge-pack"))

from bom.clean import clean_bom_rows
from bom.tables import extract_page_boms
from bom.words import _extract_ocr_words, get_page_words, is_scan_page
import score as scorer

SETS = ["drawing-set-1.pdf", "drawing-set-2.pdf", "drawing-set-3.pdf", "drawing-set-4.pdf"]
FIELDS = ("part_number", "description", "material", "quantity")


def _rows_by_item(boms: list[dict], is_scan: bool) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for b in boms:
        for r in clean_bom_rows(b["rows"], is_scan=is_scan):
            k = scorer.norm(r.get("item"))
            if k is not None and k not in out:
                out[k] = r
    return out


def main() -> int:
    pdf_dir = ROOT / "analyzer-tensor-bom-challenge-pack"
    totals = {f: [0, 0] for f in FIELDS}
    total_text_rows = 0
    total_ocr_rows = 0
    count_matches = 0
    total_pages = 0

    print(
        f"{'PDF':<18} | {'PG':>2} | {'ROWS (T/O)':>10} | {'PART_NO':>9} | {'DESC':>9} | {'MATERIAL':>9} | {'QTY':>9}",
        flush=True,
    )
    print("-" * 82, flush=True)

    for fname in SETS:
        doc = pymupdf.open(pdf_dir / fname)
        for pno, page in enumerate(doc, start=1):
            if is_scan_page(page):
                continue

            t_words = get_page_words(page)
            t_boms = extract_page_boms(t_words, page.rect.width, page.rect.height)
            t_rows = _rows_by_item(t_boms, is_scan=False)
            if not t_rows:
                continue

            o_words = _extract_ocr_words(page)
            o_boms = extract_page_boms(o_words, page.rect.width, page.rect.height, is_scan=True)
            o_rows = _rows_by_item(o_boms, is_scan=True)

            total_pages += 1
            total_text_rows += len(t_rows)
            total_ocr_rows += len(o_rows)
            if len(t_rows) == len(o_rows):
                count_matches += 1

            per_field = {f: [0, 0] for f in FIELDS}
            for k, tr in t_rows.items():
                for f in FIELDS:
                    per_field[f][1] += 1
                    totals[f][1] += 1
                sr = o_rows.get(k)
                if sr is None:
                    continue
                checks = {
                    "part_number": scorer.norm(tr["part_number"]) == scorer.norm(sr.get("part_number")),
                    "description": scorer.same_desc(tr["description"], sr.get("description")),
                    "material": scorer.norm(tr["material"]) == scorer.norm(sr.get("material")),
                    "quantity": scorer.same_qty(tr["quantity"], sr.get("quantity")),
                }
                for f, ok in checks.items():
                    if ok:
                        per_field[f][0] += 1
                        totals[f][0] += 1

            def fmt(f: str) -> str:
                a, b = per_field[f]
                return f"{a}/{b}({a/b:.2f})" if b else "-"

            rc = f"{len(t_rows)}/{len(o_rows)}" + ("*" if len(t_rows) != len(o_rows) else "")
            print(
                f"{fname:<18} | {pno:2d} | {rc:>10} | {fmt('part_number'):>9} | {fmt('description'):>9} | {fmt('material'):>9} | {fmt('quantity'):>9}",
                flush=True,
            )

    print("-" * 82, flush=True)
    print(f"Pages tested: {total_pages}, Row count exact matches: {count_matches}/{total_pages} (total rows text={total_text_rows}, ocr={total_ocr_rows})", flush=True)
    for f in FIELDS:
        a, b = totals[f]
        print(f"  {f:<12}: {a}/{b} ({a / b:.3f})" if b else f"  {f:<12}: -", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
