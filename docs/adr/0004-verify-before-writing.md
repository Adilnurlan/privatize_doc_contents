# 0004. Every output is verified before it is written

Status: accepted, 2026-12-22 (Phase 1, extended in Phase 2).

## Context

An exporter bug, or a copy of a value the parser did not know about, would leak data
silently. CLAUDE.md: export verification; never claim a document is anonymized because
detection finished.

## Decision

After export, the output is read back with the format's parser and every *surface*
(all text a reader could get out of the file, see 0005) is checked:

1. no replaced value remains (verbatim, or as the same phone or IIN digits);
2. a fresh deterministic scan finds no identifier that no reviewer saw;
3. the output can be read back at all.

If any check fails, nothing is written (exit code 2). Values the reviewer rejected may
remain and are counted as kept on purpose.

## Consequences

* Verification can refuse an export the user wanted (fail closed); the report says why.
* Verification only checks what detection and the reviewer decided. It cannot find a
  name nobody detected: reports and the CLI say so every time.
