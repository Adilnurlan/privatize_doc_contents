# 0005. Per format: parser, exporter and verification surfaces around one IR

Status: accepted, 2026-12-22 (Phase 2).

## Context

CLAUDE.md: separate parsing from detection, one intermediate representation, format
parsers and exporters independent of each other.

## Decision

* The IR is a list of text blocks, each with its origin (page, part, sheet, cell, field)
  and kind (paragraph, comment, metadata, author, ...). Detection and review work on
  blocks and never see the format.
* `Parser.parse`: bytes to IR, deterministic, so the exporter can parse the original
  again and get the same block ids. Each replacement is checked against the re-parsed
  block text before anything is changed.
* `Exporter.export`: original bytes, IR and replacement plan to new bytes.
* `Parser.surfaces`: every piece of text in a file, including what is not a block
  (all XML text and attributes of a package, PDF streams). Used by verification (0004).
* The format is detected from content, not the file name; a contradicting name is
  refused.

## Consequences

A new format is a parser, an exporter and a registry entry (`engine/formats.py`). Each
format keeps its own model of where text lives, so a place a parser does not know about
is still covered by its surfaces.
