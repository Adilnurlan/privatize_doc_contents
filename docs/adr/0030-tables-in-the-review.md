# 0030. Tables in the review, put together from cells

Status: accepted, 2026-12-27 (after the MVP; desktop 0.6.0, engine 0.1.5).

## Context

The review of DOCX, XLSX and CSV showed every cell as a paragraph of its own, under the
last one. A row of a price list became ten lines, and nobody could tell whose phone number
was whose. PDFs and images have real pages (ADR 0028); these formats have none that we
could draw: their layout is computed by Word and Excel.

Large documents were cut short: past 1500 blocks only those with detections were shown at
first, so the rest had to be asked for.

## Decision

**Tables are put together again from the cells' places.** A block already says its table or
sheet, row and column. It now also says how many rows and columns a merged cell takes
(`row_span`, `column_span` in the IR, the API and the SDKs). The engine reads them from
`w:gridSpan`, `w:gridBefore`, `w:vMerge` and `mergeCells`; the window only arranges.

**The window draws what is near the view.** `review/layout.ts` cuts the document into
chunks (at most 40 paragraphs, 400 cells or 6000 characters) and guesses their height;
`Lazy` draws those within 800 pixels of the view. When a drawn chunk is taller or shorter
than guessed, `Lazy` moves the scroll by the difference itself: WebKit, which the macOS
window uses, does not keep the place on its own.

**Before and after are one grid.** A row has the same height on both sides (CSS `subgrid`),
and both sides scroll sideways together.

**Columns are as wide as their text or replacement needs**, within limits, not as wide as
in the file. A table of a text fits its column of the window; a sheet scrolls sideways.

## Consequences

* The whole document is in the review from the start. "Только фрагменты с находками" is a
  filter for documents of more than 1500 blocks, off at first.
* Of 3000 rows, about 1100 cells are on the page at a time.
* The browser's own search does not find what is not drawn. The search of the review does:
  it looks in the whole document.
* It is not how the file looks: no fonts, colours, borders, number formats or pictures, and
  no pages. Empty rows and columns of a sheet are left out; the numbers and letters beside
  it show the gaps.

## Rejected

* **A picture of the file made by LibreOffice.** True to the file in most cases, but
  hundreds of megabytes more, another large parser of hostile files, and other line breaks
  than Word's anyway.
* **A library for virtual lists or spreadsheets.** They want rows of known height and draw
  one grid; here two sides share a row, and paragraphs stand between tables.
