# 0008. Content that cannot be inspected blocks the export

Status: accepted, 2026-12-22 (Phase 2).

## Context

Some content cannot be checked yet: embedded documents (OLE), macros, PDF JavaScript
and embedded files, scanned pages (OCR is Phase 4), text in fonts without a character
map, an Excel shared-workbook change log. Exporting such a file as if it were checked
would claim more than was done.

## Decision

Parsers report such content as *blocking* warnings. Export is refused while one
stands, unless the user passes `--allow-unsupported`; then the content is kept
unchanged and the report lists it as not inspected. Images are reported as not
inspected without blocking (OCR is Phase 4).

## Consequences

Some real files need an explicit decision before export. The refusal says what was
found and how to proceed; the report is written even when nothing was exported.
