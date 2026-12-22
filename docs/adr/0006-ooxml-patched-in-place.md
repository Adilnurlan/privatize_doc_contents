# 0006. DOCX and XLSX are patched in place, not saved by python-docx or openpyxl

Status: accepted, 2026-12-22 (Phase 2). Departs from the stack listed in CLAUDE.md.

## Context

CLAUDE.md lists python-docx for DOCX and openpyxl for XLSX, and requires "do not
destroy workbook structure" and preserving formatting. Both libraries re-serialize
every part when saving and drop what they do not model: python-docx does not expose
deleted text, field codes or text boxes; openpyxl drops shapes, some Excel extensions
and caches, and writes strings inline.

## Decision

Read the package with `zipfile` and `lxml` (no DTDs, no network, size and ratio limits)
and patch only the XML text nodes and attributes that hold replaced values. Untouched
parts are copied byte for byte, rewritten parts keep their XML declaration. A shared
model (`engine/parsers/ooxml`) maps blocks to slots (one text node or attribute each),
deduplicated, so text reached from two blocks is edited once. python-docx and openpyxl
are kept only to check that the output opens; openpyxl reads through `defusedxml`.

## Consequences

* Everything outside the replacements is preserved; the document benchmark measures it
  (step 6: 100 % text and structure kept on the synthetic corpus).
* We own OOXML details the libraries would hide: shared strings split when cells are
  decided differently, escaping in formulas (`""`) and headers (`&&`), numbers that
  become text cells.
* More code to maintain than calling `save()`.

## Rejected

* Saving through python-docx or openpyxl: loses content and formatting silently.
* Converting through another format (LibreOffice): a heavy dependency, and the same
  loss.
