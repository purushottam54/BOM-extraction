# BOM Extractor

Reads mechanical drawing PDFs, finds every bill of materials (parts list) on every page,
and writes one JSON file per PDF. It runs fully offline. No LLM or hosted AI is used.

## Install (Python 3.12)

```bash
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt 

```
## Run

```
python extract.py pdfs/ out/
python analyzer-tensor-bom-challenge-pack/score.py --validate out/
```

- `pdfs/` holds the drawing PDFs. Every `*.pdf` in the folder is processed.
- `out/` receives one `<pdf name>.json` per PDF, listing every page (`"boms": []` when a page has no BOM).
- The first run on scanned pages is slow because OCR runs on each page.

## Output format

Each row has `item`, `part_number`, `description`, `material`, `quantity` and `extra`
(for example `unit`, `level`, `weight_kg`, `remarks`, `size`). Blank or "-" cells are `null`.

## Libraries and why

| Library | Used for |
|---|---|
| PyMuPDF | Words with x/y positions from text pages; rendering pages for OCR |
| OpenCV + NumPy | Deskewing scanned pages |
| RapidOCR (onnxruntime) | OCR for scanned pages; pip-only, no system install |
| wordninja | Re-inserting spaces that OCR drops (BASEPLATE becomes BASE PLATE) |

## Tests

```
python tests/check_counts.py      # row counts per BOM page against hand-counted values
python tests/ocr_vs_text.py       # scan path against the text path on the same pages
```

These are for development only. The extractor never imports them.


## Project Structure

```text
BOM-extraction/
├── extract.py                 # Main CLI entry point. Iterates through PDFs and pages.
├── requirements.txt           # Python dependencies.
├── README.md                  # Setup and usage instructions.
├── NOTES.md                   # Approach, limitations, and future work.
├── bom/                       # Core logic modules
│   ├── words.py               # Extracts word coordinates (text layer + RapidOCR).
│   ├── tables.py              # Detects BOM headers and clusters words into rows/columns.
│   ├── clean.py               # Cleans data (deleted rows, dittos, quantities, OCR fixes).
│   └── titleblock.py          # Extracts the drawing/assembly number from the title block.
└── tests/                     # Development-only validation scripts
    ├── check_counts.py        # Compares extracted row counts against hand-counted truths.
    └── ocr_vs_text.py         # Stress-tests OCR by comparing it against the text layer.