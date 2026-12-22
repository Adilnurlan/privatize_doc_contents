# 0001. Presidio as a framework, with our own recognizers

Status: accepted, 2026-12-22 (Phase 1).

## Context

CLAUDE.md names Microsoft Presidio. Its predefined recognizers cover US and EU formats,
not Kazakhstani ones (IIN, +7 numbers, Kazakh names), and its e-mail and URL recognizers
use `tldextract`, which can download the Public Suffix List: a network request during
processing.

## Decision

Use Presidio for its registry, NLP engine abstraction and result types only. Load none
of its predefined recognizers; every recognizer is ours (`engine/recognizers`), with
unit tests. Presidio types do not leave `engine/recognizers` and `presidio_adapter.py`.

## Consequences

* Each recognizer is written and tested here, including validation (IIN checksum,
  phone numbers through `phonenumbers` with offline metadata).
* Replacing Presidio later touches two modules.

## Rejected

* Presidio's predefined recognizers: network access, formats we do not test.
* No framework: we would rebuild the registry and NLP plumbing for no gain.
