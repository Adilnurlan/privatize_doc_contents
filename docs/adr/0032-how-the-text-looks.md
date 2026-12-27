# 0032. How the text looks: headings, lists, bold text and pictures in the review

Status: accepted, 2026-12-27 (after the MVP; desktop 0.8.0, engine 0.1.7).

## Context

With tables and pages (ADR 0030, 0031) a Word file was still plain text in the review: no
headings, no numbers before clauses ("4.2." is made up by Word and is not in the text), and
nothing where a picture is. A stamp or a scanned passport in a DOCX was only a line in the
warnings.

## Decision

**The look is read apart from the text.** `GET /documents/{id}/formatting` gives, by block,
the heading level, alignment, indent, the label of a list item and the bold, italic,
underlined and struck characters; for a workbook the same of its cells, and whether they
have a colour behind them. It is not in the IR: detection, export and the saved analysis do
not depend on it. It is read from the source when first asked for (`docx_format.py`,
`xlsx_format.py`) and kept with the document.

**Numbers of lists are counted as Word counts them**: levels, starts, restarts, lists that
go on with each other, Russian letters and Roman numerals. They are drawn beside the text
and cannot be selected, for there is nothing in the text to hide.

**Pictures stand where they are in the text.** `GET /documents/{id}/pictures/{n}` gives one
as a JPEG of the engine's own drawing, never the file's bytes. With `after`, it is what the
export writes: the same function removes the values from the pixels, and a test compares the
two. When the text of the picture cannot be found again, the request is refused; the
picture as it is is never shown in its place.

**What is not shown is said.** An EMF, WMF or linked picture has a frame that tells the
person to look at it in the document.

## Consequences

* A cropped picture is shown whole: the file keeps the cropped part, and so does the export.
* Not shown: fonts, sizes, colours, table styles, the first line's indent, text set to both
  edges (the columns are narrow), charts, drawings. In a workbook also borders and number
  formats; a colour behind a cell is a neutral tint.
* The window draws the look, so lines still break elsewhere than in Word.
* For 500 pages the look takes 0.3 s and 0.4 MB, for 100 000 cells 0.4 s and 2.2 MB.
* A stamp or signature in a DOCX is now seen, but cannot be painted over by hand yet.

## Rejected

* **HTML made by the engine**: markup built from untrusted files, shown in the window.
* **The look in the blocks themselves**: every analysis file and SDK user would carry it.
