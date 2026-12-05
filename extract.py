#!/usr/bin/env python3
"""CLI entry point for BOM extraction from engineering drawing PDFs.

Usage:
    python extract.py <input_pdf_dir> <output_json_dir>
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import pymupdf

from bom.balloons import balloon_check
from bom.clean import clean_bom_rows
from bom.tables import extract_page_boms
from bom.words import get_page_words, is_scan_page
from bom.titleblock import find_drawing_number


def process_pdf(pdf_path: Path) -> dict:
    """Extract BOMs from every page of a single PDF."""
    doc = pymupdf.open(pdf_path)
    pages = []
    for page_index, page in enumerate(doc):
        scan = is_scan_page(page)
        words = get_page_words(page)
        
        raw_boms = extract_page_boms(words, page.rect.width, page.rect.height, is_scan=scan)
        
        # Find the assembly number from the title block if there are BOMs on this page
        drawing_no = find_drawing_number(words, page.rect.width, page.rect.height) if raw_boms else None
        
        boms = [
            {
                "assembly": b.get("assembly") or drawing_no,
                "rows": clean_bom_rows(b["rows"], is_scan=scan),
            }
            for b in raw_boms
        ]
        
        # --- CLAUDE'S BALLOON CHECK EDIT ---
        entry = {"page": page_index + 1, "boms": boms}
        if boms:
            boxes = [bx for b in raw_boms for bx in b.get("bboxes", []) if bx]
            entry["balloon_check"] = balloon_check(words, page.rect.width, page.rect.height, boms, boxes)
        
        pages.append(entry)
        
    return {
        "file": pdf_path.name,
        "pages": pages,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Extract Bills of Materials (BOMs) from engineering drawing PDFs."
    )
    parser.add_argument("input_dir", type=Path, help="Directory containing input PDF files.")
    parser.add_argument("output_dir", type=Path, help="Directory to write output JSON files.")
    args = parser.parse_args(argv)

    if not args.input_dir.is_dir():
        print(f"Error: input directory not found: {args.input_dir}", file=sys.stderr)
        return 1

    args.output_dir.mkdir(parents=True, exist_ok=True)
    pdf_files = sorted(args.input_dir.glob("*.pdf"))

    for pdf_path in pdf_files:
        result = process_pdf(pdf_path)
        out_path = args.output_dir / f"{pdf_path.stem}.json"
        out_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"Wrote {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())