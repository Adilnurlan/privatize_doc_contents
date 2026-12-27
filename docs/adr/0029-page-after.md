# 0029. The page after, drawn by the export's own code

Status: accepted, 2026-12-27 (after the MVP; desktop 0.4.0, engine 0.1.4).

## Context

The review showed the page as it is (ADR 0028), and the text before and after. What the
page would look like in the file was seen only after the export: a placeholder smaller than
the text around it, a bar over a table, what an area takes with it.

A whole export for each change of the review is too slow: it handles every page and then
checks the file.

## Decision

**One page is redacted by the export's code, then drawn.** `exporters/pdf.py` and
`exporters/image.py` each have one function that redacts; the export calls it for every
page, the picture for one (`redacted_page`, `redacted_picture`). There is no second
implementation that could show something else. Tests compare the picture with the page of
the exported file: both modes, a rotated page, annotations, scans, an image file.

**It happens in the child process that draws pages** (`engine/render_worker.py`), under the
same limits. The parent sends the replacements and areas with the request.

**The child has no OCR.** A scan needs the words' places again to redact them. The child
asks the parent, which has the readings of the analysis in its cache, and gives an image to
OCR only if it is not there. The cache holds 512 pages instead of 64: longer scans were read
again by the export and its check.

**`ReplacementPlan` has its own module** (`core/anonymization/plan.py`), so that the child
does not load Presidio and spaCy to import an exporter: that takes 0.2 s, not 1.6 s.

**API:** `GET /documents/{id}/pages/{n}?after=placeholder|blackout`. Without `after`, the
page as it is.

## Consequences

* **It is not verified.** Only the export checks the file, and it may still refuse. The
  window says so.
* At 1200 pixels a page of text takes 0.14 s (0.06 s as it is), a scan 0.4 s (0.09 s); the
  first page 0.33 s (measured on an M-series Mac).
* When a page cannot be redacted, the picture is refused with an error; the page as it is
  is never shown in its place.

## Rejected

* **Bars and placeholders drawn by the window over the page.** Quick, but a drawing of what
  we think the export does.
* **A full export in the background after each change.** Seconds per change on 70 pages.
