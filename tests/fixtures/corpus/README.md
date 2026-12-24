# Synthetic benchmark corpus

Every text here is invented. Names are common first names and surnames combined at
random; identifiers are generated (IINs have valid checksums but are not issued to
anyone we know of); phone numbers use ranges reserved for fiction where they exist
(+1 555-01xx, +44 20 7946 0xxx) and random numbers otherwise; e-mail domains are
`example.*` or common providers with invented local parts; IP addresses are from the
documentation ranges (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24, 2001:db8::/32) or
private ranges.

Bank details are invented too: IBANs have computed check digits and invented bank codes
(995..999); BINs have the IIN check digit and low serial numbers, so a real legal entity
may hold one (BINs of legal entities are public, not personal data); card numbers are
industry test numbers (4111 1111 1111 1111, 5555 5555 5555 4444) or random digits with a
computed Luhn digit; the bank "АО «Банк Примерный»" and its BIC `PRMRKZKA` do not exist.
Russian identifiers (ИНН, СНИЛС, ОГРН, accounts) have computed check digits on simple
digit runs (`1234567894`, `4501234568`); the БИК `044512345` and its accounts are
invented; ID card and passport numbers are random digits.

Gold lists the types detected by default (`DEFAULT_ENTITY_TYPES`). BICs are not personal
data and are off by default, so they are never gold: run with `BIC` enabled and the
BICs in the corpus count as extras.

A date is gold `DATE_OF_BIRTH` only when the text says it is someone's birth date: a
birth label, the same date as a labelled one, or the date an IIN in the sample encodes.
Contract, invoice and other dates are not gold. A year alone marks every occurrence of
its four digits, so a birth year appears once in its sample.

An organization is gold `ORGANIZATION` when it has a legal form (`ТОО «…»`, `«…» ЖШС`,
`… Ltd`), and its name without the form elsewhere in the sample. An organization only a
model would find (no legal form) is not gold: such suggestions are kept, not replaced,
and the benchmark does not score them. The dot of a form that ends a sentence or a line
(`… with Redwood Harbor Ltd.`, a CV line ending in `Inc.`) is the sentence's, not the
form's: the engine keeps it in the text, so it is not gold.

Format (YAML): a list of samples.

```yaml
- id: ru-contract-01
  lang: ru            # en | ru | kk | mixed
  kind: contract      # free text, for grouping
  text: |
    ...
  entities:           # gold annotations
    - {type: PERSON, text: "Иванов Иван"}
```

An entity's `text` marks **every** occurrence of that exact string at word boundaries,
except occurrences inside a longer annotated value of the same type.
Gold must be complete: anything personal in the text must be listed, otherwise correct
detections count as false positives.

## Documents

`engine/evaluation/document_corpus.py` builds a DOCX, XLSX, PDF and CSV per language
group from these samples, in memory, placing them where each format keeps text (and
traps: split runs, tracked deletions, hidden sheets, numbers, formula and chart caches,
invisible PDF text, multi-line CSV fields). The gold values keep their place, so
removal is measured per place. Run `scripts/benchmark_documents.py --write DIR` to look
at the documents and their anonymized versions.
