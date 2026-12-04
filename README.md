# BOM Extraction Challenge

Automated Bill of Materials (BOM) extractor for mechanical engineering drawing PDFs.

## Prerequisites

- Python 3.12+
- Tesseract OCR (`tesseract.exe` on `PATH` or at `C:\Program Files\Tesseract-OCR\tesseract.exe`)

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Usage

```powershell
python extract.py analyzer-tensor-bom-challenge-pack out/
```

Validate output format:

```powershell
python analyzer-tensor-bom-challenge-pack/score.py --validate out/
```
