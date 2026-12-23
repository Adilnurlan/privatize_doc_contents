# Phase 1: text engine

Status: implemented, except the Kazakh NER quality check (model download pending).
Scope: plain text in, anonymized plain text out, with human review in between.

## Flow

```
text file ──► TextBuilder ──► DocumentIR (paragraph blocks, offsets, lines)
                                  │
             per block: language runs (sentence split + script heuristic)
                                  │
             per run: Presidio AnalyzerEngine, language = run language
               ├─ deterministic: KZ IIN, phone, e-mail, IP          (all languages)
               ├─ names with initials ("Иванов И.И.")                (ru, kk)
               ├─ spaCy NER, PERSON                                   (en, ru)
               └─ XLM-R KazNERD on ONNX Runtime, PERSON               (kk)
                                  │
             conflicts ► propagation ► conflicts ► placeholders
                                  │
                           AnalysisResult (all "pending")  ──► analysis file (0600)
                                  │
             review: approve / reject / edit / add missed values (CLI now, desktop later)
                                  │
             anonymize (placeholder | blackout) ──► verify ──► output (only if verified)
```

## Module map

| Module | Responsibility |
|---|---|
| `engine/core/document_ir` | IR models, plain-text builder |
| `engine/core/detection` | models, language runs, NLP engine, analyzer, conflicts, propagation, Presidio adapter |
| `engine/recognizers` | deterministic recognizers, NER wrappers, registry |
| `engine/core/anonymization` | placeholders, anonymizer, result models |
| `engine/core/verification` | output verification |
| `engine/core/pipeline` | review operations, file I/O (Phase 2: document pipeline) |
| `engine/models` | which ML models are used, where they live, integrity checks |
| `engine/evaluation` | corpus benchmark |
| `engine/cli` | `privacy-engine` command |
| `engine/offline.py`, `engine/safe_logging.py` | network guard, log scrubbing |

Presidio types do not leave `engine/recognizers` and `presidio_adapter.py`.

## Decisions

**Presidio as framework, own recognizers.** Presidio provides the registry, NLP engine
abstraction and result types. None of its predefined recognizers are loaded: its e-mail
and URL recognizers use `tldextract`, which can download the Public Suffix List, and
their coverage of Kazakhstani formats is not what we test.

**No automatic model downloads.** Presidio's `SpacyNlpEngine.load()` downloads a missing
spaCy model. `LocalSpacyNlpEngine` overrides it and raises `ModelNotInstalledError`. The
Kazakh model is exported once by `scripts/export_kazakh_ner.py` (the only code that
uses the network) and verified against a SHA-256 manifest on every load.

**spaCy md, not lg.** Chosen because the network was slow during setup. md and lg NER
quality is close (lg's extra size is mostly word vectors). Switching is a two-line change
(`engine/models/registry.py`, `pyproject.toml`). Only `tok2vec` and `ner` are loaded.

**Kazakh NER: XLM-RoBERTa large fine-tuned on KazNERD** (`yeshpanovrustem/xlm-roberta-large-kaznerd`,
CC BY 4.0). spaCy has no Kazakh pipeline. The model card reports test F1 96.67 % and
PERSON F1 98.92 % on KazNERD (TV news). Exported to ONNX and int8-quantized; only
`model.safetensors` is downloaded, never the pickle file. Text is split into words the
way KazNERD is tokenized; first-sub-token labels; overlapping 512-token windows.

**Language per sentence, by script.** Deterministic and testable, no model. Kazakh is
decided by the share of lower-case words with Kazakh letters, so a Kazakh name does not
turn a Russian sentence Kazakh. A capitalised word with a Kazakh case ending
("Сәрсенбаевтың", "Нұрланға") does count: that is Kazakh grammar, not just a Kazakh
name. English needs a 2x Latin majority, so Latin brand names
keep a Russian sentence Russian. Sentences are never split after an initial.

**Context by character window, not lemmas.** Works the same for Kazakh (no lemmatizer),
cannot cross a line, and an IIN "label" must directly precede the number.

**Recall first, then review.** Score threshold 0.3; an IIN with a bad checksum right
after "ИИН" is still reported (score 0.4). Repeated values are propagated, and so are
parts of multi-word names (score x0.7).

**Fail-closed defaults.**
* A missing model is an error; `allow_degraded` continues with a warning in the result.
* Pending detections are replaced unless `--pending fail` is used.
* Overlapping spans are replaced as their union.
* Output is written only if verification passes: no replaced value remains (verbatim
  or as the same phone/IIN digits), and a fresh deterministic scan of the selected types
  finds nothing the reviewer did not reject.

**Irreversible in Phase 1.** No mapping from placeholders to originals is kept anywhere.
Encrypted local mapping storage is Phase 5; a temporary unencrypted one was not built.

## Privacy controls

* Network: `block_network()` patches `socket` for the whole CLI process (TCP connect,
  DNS) and sets `HF_HUB_OFFLINE` and similar. The whole test suite runs with sockets
  disabled (`pytest-socket`).
* Logs: engine code logs counts and ids only. The log formatter also scrubs every
  detected value, including tracebacks and Presidio's own messages. A test runs a full
  analysis at DEBUG level and checks the log.
* `repr()` of documents, blocks, entities and results never shows text.
* The analysis file contains originals: written atomically with mode 0600, never
  overwritten without `--force`, `*.analysis.json` is git-ignored.
* Reports and verification results contain counts only.
* The source file name is kept, never its full path.

## Known limitations

* Inflected and partial forms get different placeholders: "Иванов" / "Иванову",
  "Сәрсенбаев" / "Сәрсенбаевтың", "Ким Александр Викторович" / "Ким А.В.".
  Lemmatization is Phase 4. (Done in Phase 4, step 3: [ADR 0015](../adr/0015-name-forms-by-rules.md).)
* Kazakh in Latin script is detected as English. (Done in Phase 4, step 4:
  [ADR 0016](../adr/0016-kazakh-latin.md).)
* IINs written with spaces inside ("900101 300126") are not detected.
* Obfuscated e-mail addresses ("ivan [at] mail.kz") are not detected.
* Only PERSON is taken from NER; organisations, locations, addresses, dates of birth and
  bank details are later milestones.
* Phone regions are KZ, US, GB for numbers without "+"; other national formats need a
  "+" prefix.
* The corpus is small (33 samples, ~116 annotations) and written alongside the
  heuristics: scores on it are optimistic. A held-out corpus written by someone else is
  needed before quoting quality numbers.

## Quality on the synthetic corpus

Run `uv run python scripts/benchmark.py` (add `--allow-degraded` to run without XLM-R).
Measured 2026-12-22:

| | exact P | exact R | char coverage |
|---|---|---|---|
| deterministic types (all languages) | 100 % | 100 % | 100 % |
| PERSON, English | 100 % | 100 % | 100 % |
| PERSON, Russian | 100 % | 100 % | 100 % |
| PERSON, Kazakh, with XLM-R | 100 % | 100 % | 100 % |
| PERSON, mixed documents, with XLM-R | 100 % | 100 % | 100 % |
| PERSON, Kazakh, without XLM-R | 67 % | 13 % | 13 % |
| negative samples | 0 detections | | |

The two Kazakh errors left after adding XLM-R (an IIN also tagged PERSON, a sentence
with a Kazakh-inflected name read as Russian) were fixed on this same corpus, so the
100 % says the corpus passes, not that quality is 100 %.

Analysis takes about 5 ms per sample with spaCy md only and about 55 ms with XLM-R; the
Kazakh model loads in about 1 s (M1 Pro, files already in the OS cache).

## Kazakh NER on the KazNERD test split

Run `uv run python scripts/eval_kazakh_ner.py path/to/IOB2_test.txt` (the file is from
https://github.com/IS2AI/KazNERD, not in this repository). Gold tokens are used as words,
so this measures the exported model, not our tokenization or language detection.

| | P | R | F1 | model card (fp32) |
|---|---|---|---|---|
| PERSON (1,332 names) | 98.29 % | 99.02 % | 98.65 % | F1 98.92 % |
| all 25 entity types, micro | 94.39 % | 96.76 % | 95.56 % | F1 96.67 % |

11,307 sentences, 20 ms per sentence on CPU. The int8 model loses 0.27 points of PERSON
F1 against the card; only PERSON is used by the engine. KazNERD is TV news, so this is
in-domain for the model and says little about contracts or forms.
