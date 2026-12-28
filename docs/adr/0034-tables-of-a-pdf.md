# 0034. Tables of a PDF, read cell by cell

Status: accepted, 2026-12-28 (desktop 0.10.1, engine 0.1.10).

## Context

A PDF has no tables, only lines and characters. The engine read a page line by line, so a
table lost what says whose value is whose: the title above a column, and where a cell
ends. In the first manual test a table with narrow columns kept a first name with its
patronymic, a date of birth and two phone numbers broken over two lines; the same table in
a DOCX lost nothing.

PyMuPDF has `page.find_tables()`. Looked at in 1.28.2, it does not fit here: it prints to
the standard output (the probe's answer must be one exact line, ADR 0023), keeps its state
in globals, changes a rotated page of the document that is saved later, and takes
quadratic time on pages with many lines.

## Decision

**An own finder, from the lines drawn on the page** (`engine/parsers/pdf_tables.py`).
Horizontal and vertical lines that touch make a grid; spaces of the grid with no line
between them are one cell. It has no state, reads the page only, and stops at 1000 lines in
one direction and 40 000 spaces in one grid.

**Whole words are dealt to cells** by their middle, and every word goes to exactly one
place: a cell, or the paragraph it was in. A cell is a `TABLE_CELL` block with its page,
table, row, column and spans, as in DOCX, so column titles, the table view of the review
and the placeholders work without anything of their own for PDF.

**When in doubt, no table.** One column is a frame. A grid whose lines run through more
than 5 % of its words is a drawing over text: its lines would cut values in two. Both are
read line by line, as before.

**A table that goes on on the next page keeps its titles**: one without titles of its own,
first on its page, after a table of the same width that ended the page before
(`table_hints.py`).

## Consequences

* The table of the first manual test is replaced whole, and stays 100 % in the export
  check. The benchmarks did not change, except that two false replacements of the title
  "ИИН" per format are gone (another fix of the same day).
* Measured: 60 pages with tables of 45 × 6 cells are read in 1.3 s instead of 0.6 s; one
  page with 20 000 cells in 1.5 s instead of 0.6 s; a drawing of 30 000 lines in 0.1 s.
* Not found: tables without lines between their columns, and tables on scanned pages (the
  lines are pixels there). They are read line by line, and a value under a title is found
  only by what it looks like.
* A name in a cell is read alone, without the words of the cells beside it. The column's
  title makes up for it where there is one.
