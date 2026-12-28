# 0007. PDF: PyMuPDF with real redaction, pinned below 2

Status: accepted, 2026-12-22 (Phase 2). The licence question was open until
[ADR 0036](0036-licence.md).

## Context

CLAUDE.md: remove the original text, never only cover it; verify it cannot be
extracted; inspect metadata. Text in a PDF also lives in annotations, form fields,
outlines, metadata, XMP and earlier revisions.

## Decision

* PyMuPDF (MuPDF) for reading and for removal with `apply_redactions`: text under the
  areas and image pixels are removed, line art is kept. Areas are per word, inset from
  the character boxes; all areas of a page go into one annotation as quads.
* Page text comes from the content stream only; annotations and fields are read from
  their own objects. Every kept character is looked up again after export at its
  original position.
* The file is saved whole (`garbage=4`), without incremental updates, so earlier
  revisions are gone.
* Pinned `>=1.26,<2`: PyMuPDF 2.3 (MuPDF 1.28.7) shifts the text after a removed run
  left by the width of its first glyph. Upgrading needs that check to pass.

## Consequences

* **Licence**: PyMuPDF is AGPL-3.0, or commercial from Artifex. Fine for local
  development; it must be settled before the product is distributed.
* Placeholders are drawn in Helvetica on the original baseline; non-Latin replacement
  text cannot be drawn and is reported.

## Rejected

pypdf, pdfminer and similar: they extract text, but cannot remove it from content
streams reliably. Drawing black boxes: forbidden by CLAUDE.md.
