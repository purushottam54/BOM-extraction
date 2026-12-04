# Notes — BOM Extraction Challenge

## Approach

The pipeline is built around a single coordinate system (PDF points, top-left origin) so the table parser works identically on vector-text and scanned pages:

1. **Word extraction (`bom/words.py`)**: Pages with at least 15 text-layer words use PyMuPDF's `page.get_text("words")`. Scanned pages are rendered at 300 DPI, deskewed via median Hough-line angles, and passed through RapidOCR (`max_side_len=2500`, `return_word_box=True`), splitting OCR lines into words using character-box x-gaps (`1.05 * median_char_width`).
2. **Header & direction detection (`bom/tables.py`)**: Words are clustered into lines using `0.6 * median_word_height`. Adjacent words are matched longest-first against normalized and OCR-folded (`l/I/1`, `0/O`) header aliases, splitting at reject-keyword barriers (e.g., `DATE`, `APPD`, `SIGN`) so adjacent revision tables do not poison BOM headers. Reading direction (`down` vs `up`) is determined by counting short item tokens in the item column above vs below the header.
3. **Row & column extraction (`bom/tables.py`)**: Column bands are bounded at midpoints between neighboring header cells. Table bodies stop at another header, non-BOM section keywords (`REV`, `DATE`, `NOTES`, `WELD`, `HOLE`), or vertical gaps larger than `2x` the median row pitch. Item numbers are validated as an increasing run (with single-row OCR digit outlier repair and pitch-based recovery for dropped anchors), and every word is assigned to the nearest anchor's y-band.
4. **Cleaning (`bom/clean.py`)**: Drops `DELETED`/`CANCELLED`/`OMITTED`/`NOT USED` rows, resolves ditto marks (`"`, `-DO-`, and OCR variants) from the previous row, normalizes quantities/units/decimal commas, splits stacked `description / part no.` cells, and applies scan-only OCR fixes (`Ø` read as `0`/`O`, speckle dots, missing comma spaces).

## What Works

- **Text-layer extraction & spatial clustering**: Very robust — `tests/check_counts.py` matches **35 / 35** BOM pages across sets 1–5, and `score.py --validate out/` passes `OK` for all five output files.
- Handles varied column names/orders, bottom-up and top-down tables, multi-column/continued BOMs on the same page, stacked cells, and non-BOM look-alikes (title blocks, revision tables, notes).

## What Fails and Why

- **OCR on dense A3 scans**: While `check_counts.py` hits 35/35 on the challenge pack's actual pages, our synthetic OCR-vs-text benchmark (`tests/ocr_vs_text.py`, which renders text pages as images and runs them through the scan path) shows that OCR still struggles on dense A3 sheets (`18/21` row count matches; `part_number` 86.0%, `quantity` 84.9%, `material` 82.9%, `description` 61.2%):
  - **Word gluing & splitting**: RapidOCR frequently glues adjacent words in descriptions (`BEARINGHOUSING`, `HEXHEADBOLT`, `SCREW,CAP`), which hurts word-level description matching, while lowering the character-gap threshold further causes mid-word splits (`HE X`, `p art`).
  - **Item-number & header misreads**: Small single-digit item numbers (`6` read as `9`) and edge-aligned lowercase headers (`no.` read as `'ou` on set 4) can still cause missed headers or truncated runs.
- **Stretch goals not implemented**: `assembly` extraction from title blocks, multi-page BOM merging across sheets, and `balloon_check` (circle/leader detection) are not implemented yet.

## What We Would Do With Another Week

1. **Two-pass crop-and-upscale OCR pipeline**: Detect candidate table regions at medium resolution, crop each table tightly with padding, upscale/contrast-normalize the crop, and run a tuned OCR pass (or Tesseract `--psm 6` per cell) so dense A3 descriptions do not suffer from word gluing or downscaling.
2. **Line-based cell segmentation**: Use OpenCV / PyMuPDF ruling-line detection where tables are ruled to crop individual cells directly rather than relying only on x-midpoints.
3. **Stretch goals**: Parse `DWG NO` from title blocks for `assembly`, merge continued BOMs across consecutive pages, and add OpenCV Hough-circle + OCR balloon cross-checking.
