# privacy-engine

Local-first engine that detects and removes personal and confidential information
from documents before they are shared with external AI services.

All processing runs on the local machine. No document content, detection result
or mapping is sent over the network: the CLI blocks network access for its whole
process before doing anything else.

Status: Phase 2 (documents: TXT, CSV, DOCX, XLSX, PDF). See `CLAUDE.md` for requirements.

## What it detects

| Type | How |
|---|---|
| `KZ_IIN` | 12 digits, checksum + birth-date validation |
| `KZ_BIN` | 12 digits, the IIN checksum, a legal-entity type digit, a real month |
| `KZ_IBAN` | ИИК / ЖСК: `KZ` + 18 characters, ISO 13616 mod-97 check, spaced or not |
| `PAYMENT_CARD` | Luhn check and an issuer's first digit; masked forms (`**** 1234`) after a card label |
| `PHONE_NUMBER` | `phonenumbers`, Kazakhstan / US / UK formats, any `+` international |
| `EMAIL_ADDRESS` | structural validation, internationalized domains |
| `IP_ADDRESS` | IPv4 / IPv6 via `ipaddress` |
| `PERSON` | spaCy (English, Russian), XLM-RoBERTa KazNERD (Kazakh), names with initials |
| `BIC` | БИК / SWIFT of Kazakh banks. Off by default: it names a bank, not a person |

Every type is on by default except `BIC`. Choose types with `--entities`, e.g.
`--entities PERSON,KZ_IIN,KZ_BIN,KZ_IBAN,PAYMENT_CARD,PHONE_NUMBER,EMAIL_ADDRESS,IP_ADDRESS,BIC`
to add BICs. Not detected yet: dates of birth, addresses, organization names (planned,
`docs/architecture/categories.md`).

Languages: English, Russian, Kazakh, also mixed inside one document.

## Install

```bash
uv sync                                   # dependencies and spaCy pipelines
# Kazakh NER model, once (needs network, ~2.3 GB download):
uv sync --group export
uv run --no-sync python scripts/export_kazakh_ner.py
uv sync                                   # drop the export-only packages again
uv run privacy-engine doctor              # everything present and verified?
```

## Use

```bash
privacy-engine analyze contract.txt                 # -> contract.txt.analysis.json (0600)
privacy-engine review contract.txt.analysis.json -i contract.txt   # approve / reject / edit
privacy-engine review contract.txt.analysis.json -i contract.txt --add "Проект Сокол" --type PROJECT
privacy-engine review contract.txt.analysis.json -i contract.txt --reject-text "React"
privacy-engine anonymize contract.txt -a contract.txt.analysis.json  # -> contract.anonymized.txt
privacy-engine process contract.txt                 # analyze + anonymize, no review
```

* Review: approving or rejecting a value decides every pending occurrence of it (same
  text and type); `a1` / `r1` decide one occurrence only. `--approve-text` and
  `--reject-text` decide a value without the interactive loop.
* Formats: plain text, CSV/TSV, DOCX, XLSX and PDF. The format is detected from the
  file's content; `privacy-engine doctor` lists what is supported.
  Analysis files from Phase 1 are refused: run `analyze` again.
* Documents with content that cannot be inspected (embedded objects, macros, an Excel
  shared-workbook change history) are refused on export unless `--allow-unsupported` is
  given; that content is kept as is.
* PDF: text is really removed (redaction), not covered. Scanned pages and text that
  cannot be read refuse the export (OCR is Phase 4). Check the pages named in a
  `pdf_layout_changed` warning.
* XLSX: a value found in a sheet name, defined name or table name refuses the export
  (formulas refer to those names): rename it in Excel, or reject that detection.
* Detections nobody reviewed are replaced by default (`--pending redact`);
  `--pending fail` refuses to anonymize until everything is reviewed.
* `--mode placeholder` (default): `[PERSON_001]`, the same value always gets the
  same placeholder. `--mode blackout`: fixed-width `█████`.
* Before writing, the output is verified: no replaced value may remain, and a fresh
  scan must find no unreviewed identifiers. If verification fails, nothing is written
  (exit code 2).
* `anonymize` and `process` print a report: what was inspected, found and replaced, what
  could not be inspected, what the export changed besides the replacements, and
  verification. `--report report.json` also writes it; it holds counts and warnings
  only, no values or file names.
* The analysis file contains the original values. Keep it private, delete it when done.
* Anonymization is irreversible in Phase 1: no mapping back to the originals is kept.

Automatic detection is never complete. Always check the output before sharing it.

## Development

```bash
uv run pytest                # tests run with networking disabled
uv run ruff check . && uv run mypy
uv run python scripts/benchmark.py             # detection quality on the text corpus
uv run python scripts/benchmark_documents.py   # the whole pipeline on synthetic documents
```

Design decisions are recorded in `docs/adr`; what each phase built is in
`docs/architecture`.

The benchmarks use synthetic data only (`tests/fixtures/corpus`); their scores describe
that corpus, not real documents.
