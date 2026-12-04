# BOM Extraction Challenge

Automated Bill of Materials (BOM) extractor for mechanical engineering drawing PDFs. Extracts structured BOM tables from both vector-text PDFs and scanned drawing sheets into one JSON file per PDF.

## Prerequisites

- Python 3.12+
- No system OCR binary required (uses `rapidocr-onnxruntime` in Python).

## Installation

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Usage

Run on a directory of PDFs with one command:

```powershell
python extract.py analyzer-tensor-bom-challenge-pack out/
```

Validate output format:

```powershell
python analyzer-tensor-bom-challenge-pack/score.py --validate out/
```

Run the row-count check and OCR-vs-text diagnostic:

```powershell
python tests/check_counts.py
python tests/ocr_vs_text.py
```

## Libraries Used and Why

- **PyMuPDF (`pymupdf`)**: Fast extraction of positioned text-layer words (`page.get_text("words")`) and high-DPI page rendering (`page.get_pixmap(dpi=300)`) with a single top-left PDF-point coordinate system and no Poppler dependency.
- **OpenCV (`opencv-python-headless`) + NumPy**: Hough-line skew estimation and affine deskewing for scanned sheets before OCR.
- **RapidOCR (`rapidocr-onnxruntime`)**: Pure-Python ONNX OCR engine with character-level bounding boxes (`return_word_box=True`) to recover word spacing on scanned drawings without external system binaries.
- **pytest**: Test runner for validation and diagnostics.

## Project Structure

- `extract.py`: CLI entry point (`python extract.py <pdf_dir> <out_dir>`).
- `bom/words.py`: Unified word extraction (text layer vs. 300-DPI deskew + RapidOCR).
- `bom/tables.py`: Line clustering, BOM header detection, reading direction, column bands, row-anchor assignment, and multi-block merging.
- `bom/clean.py`: Row cleaning (deleted rows, ditto marks, quantity/unit/weight/level parsing, stacked cell splitting, scan OCR fixes).
- `tests/`: Row-count verification (`check_counts.py`, `expected_counts.py`) and OCR-vs-text benchmark (`ocr_vs_text.py`).
