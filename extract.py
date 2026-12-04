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


def process_pdf(pdf_path: Path) -> dict:
    """Extract BOMs from every page of a single PDF."""
    doc = pymupdf.open(pdf_path)
    pages = []
    for page_index in range(len(doc)):
        pages.append({
            "page": page_index + 1,
            "boms": [],
        })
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
    pdf_files = [p for p in pdf_files if not p.name.startswith("Analyzer-Tensor-BOM-Challenge")]

    for pdf_path in pdf_files:
        result = process_pdf(pdf_path)
        out_path = args.output_dir / f"{pdf_path.stem}.json"
        out_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"Wrote {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
