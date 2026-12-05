# NOTES

## Approach

1. **Words with positions.** Text pages use the PyMuPDF text layer. Scanned pages (fewer than 15
   text-layer words) are rendered at 300 dpi, deskewed with OpenCV and read with RapidOCR. The boxes
   are converted back to PDF points so both paths use the same coordinates.
2. **Find BOM headers.** Header cells are matched against synonym lists (ITEM / POS / S.NO / FIND NO,
   QTY, PART NO / ARTICLE NO / DRG NO, DESCRIPTION / DESIGNATION / PART NAME / NOMENCLATURE,
   MATERIAL / MATL). A header needs an item column plus a description or part-number column.
   Headers containing words like REV, DATE, HOLE or WELD are rejected, which keeps revision, hole,
   weld and drawing-list tables out. Matching is tolerant of common OCR confusions.
3. **Direction.** Tables read down (header on top) or up (header at the bottom, items numbered upward).
4. **Rows and columns.** Column bands come from the header cell positions. Rows are anchored on the
   item-column numbers, so wrapped lines and stacked cells attach to the right row. A table ends at a
   large vertical gap, a stop keyword (NOTES, REV...), or a break in the item numbering. If OCR drops
   an item number, the row is recovered from the row pitch. Blocks of the same table on one page are
   merged when the item numbering continues.
5. **Cleaning.** Drop deleted / cancelled / not-used rows. Resolve ditto marks (", -DO-). Convert
   decimal commas. Keep AR and REF as strings. Split "1 SET" into quantity 1 and `unit: SET`. Split a
   stacked description + part number. Put unit, level and weight in `extra`. Fix common OCR errors
   (Ø read as 0, glued words, comma spacing).
6. **Assembly number.** It comes from the DRAWING NO. label in the title block (`bom/titleblock.py`).

## What works

- Row counts match my hand counts on all 35 BOM pages across the five sets, and pages without a BOM
  come out empty. The expected counts were counted by hand from the PDFs (with AI assistance) and
  are checked by `tests/check_counts.py`.
- I spot-checked about 15 rows by hand across sets 1-5 (text and scanned pages), including deleted
  rows, dittos, AR / REF, decimal commas and units.
- Bottom-up tables, two BOMs on one page, and a BOM split into several column blocks on one page are
  handled.
- Assembly numbers were checked against the title blocks on all 35 BOM pages.

## What fails or is weak

- **Scanned pages are the weakest part.** To test them I rendered 21 text-layer BOM pages from sets
  1-4 to images, ran them through the scan path, and compared with the text path. Row counts matched
  on 18 of 21 pages (228 of 258 rows found). Field agreement was part_number 86%, description 66%,
  material 83%, quantity 85%. This used clean renders, so real speckled scans are probably worse.
- **Set 4 p1 and p13 fail that test** (10 of 36 rows and 0 of 3 rows from OCR). Set 4 uses lowercase
  text. I did not find the cause, so a similar office style could fail the same way on the hidden set.
- **Descriptions on scans** are the weakest field. wordninja can leave unusual words glued, and
  `extra.size` text from OCR is not cleaned (for example `FORCYL040` instead of `FOR CYL Ø40`).
- **I have no answer key.** `score.py` only checks the JSON shape. Row counts are checked by a script
  against my hand counts, and field values were only spot-checked.
- **Overfitting risk.** I had only five sets. I audited the code for file-specific strings, page
  numbers and fixed pixel values and replaced them with relative thresholds, but some tuning toward
  these sets probably remains.
- **Header synonyms are risky.** A broader list matched "Name" in a revision table and broke one BOM
  header, so that alias was removed. Other short aliases (DESC, MARK, FIND, WT) are still in and
  untested on unseen sets. Unseen sets may use header words that are not in the list. Body-stop
  keywords (REV, DATE, NOTES, WELD, HOLE) end a table at any line containing them, so a part named
  "WELD NUT" could cut a table short.
- **Not implemented:**
  - The balloon cross-check. A text-only attempt gave wrong lists on most pages, so I removed it.
  - Joining a BOM across sheets into one BOM. A continued BOM stays as separate BOMs on separate
    pages, in order.
  - Merged-cell rows (text spanning several columns). No sample page had one, so that rule is
    untested.

## With another week

- Find why set 4 p1 and p13 fail on OCR, and add a better OCR model or a second pass on table crops.
- Hand-label more pages for a real answer key and run a proper accuracy test.
- Add the balloon cross-check (using circle detection), cross-sheet joining, and merged-cell rows.
- Replace wordninja with a drawing-specific vocabulary (ASSY, DIN, ISO, SHCS...).
- Test on more drawing styles to find where the header synonyms and the stop rules break.