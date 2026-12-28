# 0035. The names' model reads several texts at once

Status: accepted, 2026-12-28 (desktop 0.10.1, engine 0.1.10).

## Context

In the first manual test a PDF of 70 pages took 35 to 40 seconds. On an invented one of the
same length 34 of 39 seconds went to detection, nearly all of it to XLM-R (ADR 0014), which
read one paragraph after another. ONNX Runtime spreads one text over the processor's cores,
but a paragraph is too short to gain much from it.

Measured on 160 paragraphs (M1 Pro, 8 performance cores), and on one text of 7 500
characters:

| Setup | 160 paragraphs | One long text |
| --- | ---: | ---: |
| one by one, all cores for each (before) | 7.5 s | 1.35 s |
| 8 at once, one core for each | 3.8 s | 5.35 s |
| 8 at once, all cores for each | 4.1 s | 1.34 s |

## Decision

**Before the analysis, the model reads the document's texts up to eight at once**
(`KazakhNerRecognizer.prepare`), with the session set up as before: the third row. The
analysis then goes through the document in order and takes what was read.

**No batches.** Texts put in one batch get slightly different numbers from an int8 model,
which scales its input to what is in it, so a finding would depend on its neighbours.

**What was read is let go when the analysis ends**, also after an error: it is made from the
document's text. The time limit of an analysis (`PRIVACY_ENGINE_DETECTION_SECONDS`) also
stops the reading ahead. Nothing is read ahead when neither names nor organizations are
wanted.

## Consequences

* The same findings, scores and placeholders with and without it: compared on the
  70-page PDF (2 659 findings) and three texts.
* From opening to findings, 70 pages take 24 s instead of 35 s, and the held-out benchmark
  57 s instead of 99 s. Peak memory is the same, 1.9 GB. One paragraph takes as long as
  before.
* A computer with fewer cores gains less. More speed needs a smaller model, which ADR 0014
  weighed against the names it misses.
