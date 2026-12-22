# 0009. Identity metadata is removed; author names are candidates

Status: accepted, 2026-12-22 (Phase 2).

## Context

Files carry who made them: document author, last modified by, company, manager,
comment and revision authors, threaded-comment persons, saved folder paths, PDF
annotation authors, thumbnails of the first page. Names of authors also appear in the
text (Excel and Numbers start a comment with "Author name:").

## Decision

* Identity fields are removed or set to "Author" on export by default, and thumbnails
  are deleted. Text fields (title, subject, keywords) go through detection like any
  other text.
* Every author name becomes a person candidate for review (block kind `author`), so
  its copies in the text are found and replaced by propagation.

## Consequences

The export changes metadata beyond the replacements; the report lists it under
"changed by the export". Revision history in DOCX is kept (both inserted and deleted
text are anonymized); accepting all changes is a planned option.
