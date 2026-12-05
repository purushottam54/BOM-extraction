# NOTES

## Approach

1. **Words with positions.** Text pages: PyMuPDF text layer. Scanned pages (fewer than 15 text-layer
   words): render at 300 dpi, deskew with OpenCV, read with RapidOCR, and convert the boxes back to
   PDF points so both paths use the same coordinates.
2. **Find BOM headers.** Header cells are matched against synonym lists (ITEM / POS / S.NO / FIND NO,
   QTY, PART NO / ARTICLE NO / DRG NO, DESCRIPTION / DESIGNATION / PART NAME / NOMENCLATURE,
   MATERIAL / MATL). A header needs an item column plus a description or part-number column.
   Headers containing words like REV, DATE, HOLE or WELD are rejected, which keeps revision, hole,
   weld and drawing-list tables out. Matching is tolerant of OCR confusions.
3. **Direction.** Tables read down (header on top) or up (header at the bottom, items numbered upward).
4. **Rows and columns.** Column bands come from the header cell positions. Rows are anchored on the
   item-column numbers, so wrapped lines and stacked cells attach to the right row. A table ends at a
   large vertical gap, a stop keyword (NOTES, REV...), or a break in the item numbering. If OCR drops
   an item number, the row is recovered from the row pitch. Blocks of the same table are merged.
5. **Cleaning.** Drop deleted / cancelled / not-used rows. Resolve ditto marks (", -DO-). Convert
   decimal commas. Keep AR and REF as strings. Split "1 SET" into quantity 1 and `unit: SET`. Split a
   stacked description + part number. Put unit, level and weight in `extra`. Fix common OCR errors
   (Ø read as 0, glued words, comma spacing).
6. **Assembly Number.** Assembly comes from the DRAWING NO. label in the title block (`bom/titleblock.py`).
7. **Balloon Check.** Items on the drawing are compared with the BOM rows. Numbers sitting alone in
   the drawing area (not in tables or notes) are treated as balloons.

## What works

- Row counts match my hand count on all 35 BOM pages across the five sets, and pages without a BOM
  come out empty. I counted the rows by hand from the PDFs.
- I checked field values by hand across sets 1, 2, 3, 4 and 5 (text and scanned pages), including 
  deleted rows, dittos, AR / REF, decimal commas and units.
- Bottom-up tables, two BOMs on one page, a BOM continuing across sheets, and a BOM split into
  several column blocks are handled.
- The balloon check correctly identifies the sample mismatch on Set 1 page 3 (item 8 missing a balloon, balloon 12 missing a row).

## What fails or is weak

- **Scanned pages are the weakest part.** To test them I rendered 21 text-layer BOM pages from sets
  1-4 to images, ran them through the scan path, and compared with the text path:
  row counts matched on 18 of 21 pages (228 of 258 rows found). Field agreement was part_number 86%,
  description 66%, material 83%, quantity 85%. This used clean renders, so real speckled scans are
  probably worse.
- **Set 4 p1 and p13 fail that test** (10 of 36 rows and 0 of 3 rows from OCR). Set 4 uses lowercase
  text. I did not find the cause, so a similar office style could fail the same way on the hidden set.
- **Descriptions on scans** are the weakest field. wordninja can leave unusual words glued, and
  `extra.size` text from OCR is not cleaned (for example `FORCYL040` instead of `FOR CYL Ø40`).
- **I have no answer key.** `score.py` only checks the JSON shape. Row counts are checked by a script
  against my hand counts. Field values were only spot-checked.
- **Overfitting risk.** I had only five sets. I audited the code for file-specific strings, page
  numbers and fixed pixel values and replaced them with relative thresholds, but some tuning toward
  these sets probably remains.
- **Header synonyms are risky.** A broader list matched "Name" in a revision table and broke one BOM header, so short generic aliases were removed. Unseen sets may use header words that aren't in the list. Body-stop keywords (REV, DATE, NOTES, WELD, HOLE) end a table at any line containing them, so a part named "WELD NUT" could cut a table short.
- **Balloon check is heuristic.** It uses isolated item-like numbers outside BOM tables, with no circle detection, and is exact-match, so pages with dimension numbers or tight spacing may mismatch.
- **Merged-cell rows** (text spanning several columns) are not handled, and no sample page had one.
- **Cross-sheet joining** is not implemented; a BOM that continues on the next sheet is kept as two BOMs on two pages, in order.

## With another week

- Find why set 4 p1 and p13 fail on OCR, and add a better OCR model or a second pass on table crops.
- Hand-label more pages for a real answer key and run a proper accuracy test.
- Replace wordninja with a drawing-specific vocabulary (ASSY, DIN, ISO, SHCS...).
- Test on more drawing styles to find where the header synonyms and the stop rules break.