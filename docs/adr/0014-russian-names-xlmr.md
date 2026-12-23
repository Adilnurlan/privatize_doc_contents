# 0014. Russian names: the XLM-R KazNERD model, spaCy as the fallback

Status: accepted, 2026-12-23 (Phase 4, step 2; spaCy lg measured the same day). Extends
0003.

## Context

Russian names came from spaCy `ru_core_news_md`. Phase 4, step 1 measured it on
FactRuEval-2016 (news, MIT) and on generated documents: about 6 % of name characters on
the FactRuEval test set and 4 % in generated Russian documents were left in the text.
Misses cluster in inflected names (Kazakh women's names in the genitive, -ская
surnames), names alone on a line and names inside lines of another language.

The plan chose the model by recall on names, on both kinds of data.

## Candidates

Each was put in place of the Russian spaCy pipeline inside the engine, everything else
unchanged (propagation, name filters, the rules), and run in its own process
(`scripts/compare_russian_ner.py`). PERSON, exact P / R, and the share of gold name
characters removed by any detection ("cover"):

| Candidate | FactRuEval test (1387 names) | Generated ru, held-out (450) | Generated mixed, held-out (425) | ms / FactRuEval doc | Peak memory |
| --- | --- | --- | --- | --- | --- |
| spaCy `ru_core_news_md` (until now) | 90.8 / 90.0, cover 94.8 % | 97.5 / 94.4, cover 95.3 % | 96.5 / 85.2, cover 85.7 % | 64 | 2.2 GB |
| Slovnet `ner_news_v1` + Navec | 93.7 / 90.7, cover 95.4 % | 98.1 / 94.0, cover 95.4 % | 92.5 / 81.2, cover 83.1 % | 43 | 1.7 GB |
| **XLM-R KazNERD (installed for Kazakh)** | **94.2 / 91.9, cover 97.0 %** | **100 / 100, cover 100 %** | **98.2 / 90.6, cover 90.4 %** | 559 | 1.8 GB |
| XLM-R and spaCy md together | 89.3 / 92.3, cover 97.7 % | 99.8 / 99.8, cover 99.9 % | 98.2 / 90.6, cover 90.4 % | 595 | 3.0 GB |

FactRuEval devset (741 names): md 91.0 / 91.1, Slovnet 95.5 / 92.2, XLM-R 97.7 / 96.9,
both 90.8 / 96.4. The dev split of the generated documents gives the same order. Peak
memory is the whole process: the Kazakh model is loaded in every row (mixed documents
have Kazakh text), so a row without the Russian spaCy pipeline is smaller.

Neither spaCy's Russian models (trained on Nerus) nor Slovnet (trained on Nerus; its
README uses FactRuEval for evaluation only) were trained on FactRuEval; KazNERD is
Kazakh TV news.

## Decision

Russian names come from the XLM-R KazNERD model already installed for Kazakh. One ONNX
session serves both languages (`KazakhNerRecognizer.for_language`), so memory does not
grow; the Russian spaCy pipeline is not loaded. `EngineSettings.xlmr_languages`
(default Kazakh and Russian, nothing else allowed) controls it. If the model is missing
and `allow_degraded` is set, Russian falls back to `ru_core_news_md` with the warning
`ru_ner_fallback`; without `allow_degraded` a missing model is an error, as before.

## Consequences

* Recall and coverage on names rise on every set measured: on FactRuEval test coverage
  94.8 % → 97.0 %, overlap recall 93.6 % → 96.4 %; generated Russian documents 95.3 % →
  100 %; mixed 85.7 % → 90.4 %. Exact precision rises too (90.8 % → 94.2 % on
  FactRuEval).
* Russian text is about 9 times slower to analyse (FactRuEval: 559 ms against 64 ms per
  document of 2 700 characters on average, Apple Silicon, CPU). The generated benchmark
  takes 115 ms per sample instead of 64. A 100-page Russian document takes tens of
  seconds; the desktop application shows the document's stage while the engine works.
* `ru_core_news_md` stays installed: it is the fallback, and its download is small
  (39 MB). The Russian spaCy pipeline no longer suggests organizations; XLM-R does.
* A Kazakh-trained model is used for Russian because it measured best, not because of
  its training data. The test gate `test_person_with_real_model` keeps the Russian
  corpus at the regression floor with the real model; the other tests use a fake Kazakh
  model, so Russian runs on spaCy there.

## Rejected

* **spaCy `ru_core_news_lg`**: no better than md, and below XLM-R everywhere. It was
  measured later, on the code after step 3 and the generator changed there, so the other
  rows of the table above are not comparable with it; md and XLM-R were measured again
  with it:

  | Candidate | FactRuEval test | Generated ru, held-out | Generated mixed, held-out | ms / FactRuEval doc | Peak memory |
  | --- | --- | --- | --- | --- | --- |
  | spaCy `ru_core_news_lg` | 89.4 / 89.8, cover 94.6 % | 92.7 / 96.4, cover 96.9 % | 96.8 / 85.9, cover 86.6 % | 63 | 2.7 GB |
  | spaCy `ru_core_news_md` | 90.8 / 90.2, cover 95.0 % | 97.5 / 95.3, cover 96.5 % | 96.5 / 85.2, cover 85.7 % | 56 | 2.1 GB |
  | XLM-R KazNERD | 94.2 / 92.0, cover 97.0 % | 100 / 100, cover 100 % | 98.5 / 90.4, cover 90.1 % | 494 | 1.7 GB |

  Its first run found nothing: the engine mapped the labels only of the pipelines in its
  registry, so every PER of an unlisted pipeline was dropped without a word. A pipeline
  missing from the registry now takes the labels of its language's pipeline.
* **Slovnet**: the fastest and more precise than md on news, but its recall and coverage
  are below XLM-R everywhere and below md on mixed documents. It would add two packages
  (MIT) and two model files.
* **XLM-R and spaCy together**: 0.7 points more coverage on FactRuEval, but overlap
  precision falls from 97.3 % to 92.3 %: spaCy's extra names are mostly not names, and
  every one is a highlight a reviewer must reject. Memory 3.0 GB.
* **A Russian fine-tuned transformer**: none is installed; downloading and evaluating one
  is left until a measured gap calls for it.
