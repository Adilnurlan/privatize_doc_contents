# 0031. Approximate pages of DOCX, from the marks Word leaves

Status: accepted, 2026-12-27 (after the MVP; desktop 0.7.0, engine 0.1.6).

## Context

A DOCX is one long text: it has no pages, Word lays it out anew each time. In a long
contract the review then has no page to turn to, no overview, and no count of what was
looked at, all of which a PDF has.

## Decision

**The pages are read from the file.** When Word saves, it writes where each page began
(`w:lastRenderedPageBreak`). With page breaks, "page break before" and sections this gives
about the pages the author saw (`parsers/docx_pages.py`). A break and the mark behind it
are one page; the cells of a row are read side by side, since each has its own mark.

**They have a field of their own, `about_page`,** beside the exact `page` of a PDF. Reports,
locations and warnings use only `page`, so an approximate number is never given as a fact.
The window writes "≈ стр. 3 из 30" and "стр. 3, примерно".

**No numbers are made up.** Many programs write no marks. Then the breaks alone are used,
and only if no page between them has more than 8000 characters. Otherwise the document has
no pages in the review, as before.

**The small pages are sketches**: lines where words are, the grid of tables, orange where
something will be hidden (`review/sketch.ts`). They are drawn by the window from the text it
has already.

## Consequences

* A paragraph or a table row that goes on over a page is shown whole, where it begins.
* Headers, footers, notes and comments come after the pages, as before.
* The numbers are those of the last time Word saved the file. Another program may have
  changed the text since and left the old marks.
* "Page break before" that comes from a style is seen only through Word's marks.
* Going to a place holds it while what is around it is being drawn (`settle.ts`): heights
  are guesses until then, and the page asked for moved away.

## Rejected

* **Pages of so many characters each** where there are no marks: numbers without a source.
* **Laying the text out ourselves, or with LibreOffice**: see ADR 0030.
