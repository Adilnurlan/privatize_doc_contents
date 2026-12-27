# 0028. Areas of pages painted over by hand, on the real page

Status: accepted, 2026-12-27 (after the MVP; desktop 0.3.0, engine 0.1.3).

## Context

The engine finds and removes text. A signature, a stamp, a photo, handwriting that OCR
does not read stay in the exported file, and the review showed only the document's text,
where nothing of this is visible. The text view cannot say "hide this place" either: there
is no value to choose.

Checked before deciding, with MuPDF 1.28.2:

* A redaction with `images=2, graphics=2, text=0` clears the pixels of every kind of image
  (RGB, grey, CMYK, 1-bit, masks, indexed, inline, with alpha), removes vector paths and
  text, inside form XObjects too, on rotated pages too. An image that another page also
  shows stays whole there.
* It does not remove the page's own colour gradients (shadings).
* It leaves annotations and form fields: their appearance is drawn separately.
* It counts a curve's control points as the curve: a signature 55 points away from an area
  was removed.

## Decision

**A person paints over an area; there is no detection of signatures.** An area is a place on
one page, or the same place on every page, as shares of the page as shown. It is kept with
the analysis, in memory only.

**Everything under an area is removed, then a black bar is drawn** (`exporters/pdf_areas.py`):

* text, image pixels, links; annotations and form fields that touch the area, whole;
* drawings that touch it. Rules and rectangles are drawn again without their part under
  the area, so a table keeps its lines. A drawing MuPDF removed without need is drawn
  again. Any other is gone whole. The page is compared before and after, and the export
  warns (`pdf_area_drawings_removed`) when it changed outside the area;
* a box that covered text or a picture is put back on top of it: behind it, it would show
  what it hid;
* in an image file the pixels are filled in every channel, and made opaque.

**The export is checked for it, without trusting the exporter.** In the written file, under
each area there may be no character, annotation, link or drawing except the exact bar; with
the bar taken off a copy, the place must be one flat colour. Otherwise verification fails
(`areas_failed`, the pages) and nothing is written. That is what happens over a gradient.

**The page is a picture drawn by a child process** (`core/pipeline/render.py`,
`engine/render_worker.py`): drawing runs more of MuPDF than reading does, on a file nobody
checked, and MuPDF is not thread safe. The child is started as the probe is (ADR 0023):
sandboxed, no network, no environment, limits on time and memory. There is one, for the
document looked at last; it ends when the document is closed or after two minutes.

**API:** `GET /documents/{id}/layout` (page sizes; where each detection is),
`GET /documents/{id}/pages/{n}?width=` (a JPEG in base64), `GET` and `POST
/documents/{id}/areas` (the whole list, so undo is the list before). `no-store`, like
everything that shows the document. The window shows pictures as `data:` addresses, which
its CSP already allowed.

## Consequences

* Highlights on the page and areas work for PDF and image files. DOCX, XLSX, CSV and text
  have no pages: the API answers `no_pages`, the window shows the text only.
* The person must look at every page. The window says so, and counts the pages seen.
* An area hides a place, not a value: the same words elsewhere stay unless hidden as a
  value.
* Seventy pages: a page is drawn in 0.1 to 0.15 s; an area on every page adds 2 to 5 s to
  the export (measured on an M-series Mac).

## Rejected

* **A black rectangle over the place.** The content stays in the file (CLAUDE.md, 7).
* **Finding signatures and stamps automatically.** No model here does it reliably, and a
  hint that misses one is worse than none. Pages worth a look may be pointed out later.
* **Pages turned into pictures.** It would remove everything hidden, and also the text,
  search and accessibility of the whole document.
* **Drawing pages in the window** (pdf.js). A second PDF reader, in the process that holds
  the token, which would show something else than the engine redacts.
