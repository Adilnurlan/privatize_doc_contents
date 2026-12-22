# 0010. Reports carry counts and warnings, never values

Status: accepted, 2026-12-22 (Phase 2).

## Context

The report of an export is meant to be kept, shown in the desktop app and served by the
local API. File names, sheet names and folder paths can themselves be personal data
("Иванов_договор.docx").

## Decision

`DocumentReport` (`engine/core/pipeline/report.py`) holds hashes and sizes of source and
output, block counts by kind, detections by type, method, status and kind of place,
replacements by type, the state of human review, warnings by kind (not inspected,
detection limited, worth a look, changed by the export), verification counts, and a
fixed statement that automatic detection is never complete. No values, no file name, no
sheet names. Warning messages are written never to include document text. Every warning
code has a kind; unknown codes are shown as worth a look, blocking ones as not
inspected.

## Consequences

The report can be stored and shared without the analysis file, which is the only file
that holds original values (mode 0600). A test builds the report for every document of
the synthetic corpus and checks that no gold value, file name or sheet name is in it.
