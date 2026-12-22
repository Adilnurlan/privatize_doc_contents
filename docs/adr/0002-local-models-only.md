# 0002. Models are local, verified, and never downloaded at run time

Status: accepted, 2026-12-22 (Phase 1).

## Context

CLAUDE.md: all inference local, no network during processing, no silent cloud fallback.
Presidio's `SpacyNlpEngine.load()` downloads a missing spaCy model, and Hugging Face
libraries fetch files on first use.

## Decision

* spaCy models are Python packages installed with the project (`uv sync`). A missing
  model raises `ModelNotInstalledError` instead of downloading.
* The Kazakh model is exported once by `scripts/export_kazakh_ner.py`, the only code
  that uses the network, into a local model store with a SHA-256 manifest checked on
  every load.
* The CLI blocks sockets for the whole process before anything else runs; the test
  suite runs with sockets disabled.
* A missing model is an error; `--allow-degraded` continues and records a warning.

## Consequences

Installation has an explicit model step; `privacy-engine doctor` reports what is
installed and verified. Offline behaviour is tested, not assumed.
