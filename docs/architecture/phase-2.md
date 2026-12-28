# Phase 2: document processing

Status: approved 2026-12-22; all seven steps built. "As built" describes what landed;
the decisions are also recorded as ADRs (`docs/adr`). What is left is listed under
"Left after Phase 2".

Goal: `privacy-engine process contract.docx` writes an anonymized DOCX, PDF, XLSX or CSV,
independently verified after export. If verification fails, nothing is written (as for
text in Phase 1). Detection, review and placeholders are unchanged from Phase 1.

## Core changes

* **IR v2.** `DocumentFormat` gains `csv`, `docx`, `xlsx`, `pdf`; `BlockKind` gains a
  kind per place text lives in a format. Each block carries its origin (page, package
  part, sheet, cell, metadata field). `DocumentIR.text` is kept only for formats that are
  rebuilt from one text stream (TXT, CSV).
* **Analysis bound to the source bytes.** `source_sha256` is the SHA-256 of the file as
  read, and the analysis records the format (`schema_version: 2`; v1 files are refused).
* **Per-format parser, exporter and verification surfaces.**
  * `Parser`: bytes -> IR. Parsing is deterministic, so the exporter can parse the
    original again and get the same block ids. Each entity is checked against the
    re-parsed block text before anything is replaced.
  * `Exporter`: original bytes + IR + replacement plan -> new bytes.
  * `Parser.surfaces`: every piece of text a reader could get out of a file. Used to
    verify the export.
* The original is read into memory once; no temporary copies. Output is written
  atomically.

## As built

### Step 1: core

| Module | Responsibility |
|---|---|
| `engine/core/document_ir/models.py` | IR v2: `BlockOrigin`, optional text stream |
| `engine/parsers/base.py` | `SourceFile`, `Parser` (parse, surfaces), document errors |
| `engine/parsers/text.py` | plain text |
| `engine/exporters/base.py`, `text.py` | `Exporter`, plain text |
| `engine/formats.py` | format detection by content, handlers of implemented formats |
| `engine/core/anonymization/anonymizer.py` | `plan_replacements`, `apply_to_text`, `verify_surfaces` |
| `engine/core/pipeline/documents.py` | `load_document`, `export_document` |
| `engine/core/pipeline/files.py` | source reading (200 MiB limit), atomic writes |

* The analysis is `schema_version: 2`: `format` and `source_sha256` (hash of the file
  bytes). For a cp1251 file the hash is of the cp1251 bytes, so the analysis still
  matches after the file is read again.
* Detection recognizes PDF, DOCX, XLSX and CSV and refuses them as "not supported yet"
  until their step lands. Legacy `.doc`/`.xls` and password-protected Office files
  (OLE compound files), PPTX/ODT, and files whose name contradicts their content are
  refused.
* If the output cannot be read back by the format's parser, verification fails
  (`readable: false`) and nothing is written.

### Step 2: CSV

| Module | Responsibility |
|---|---|
| `engine/parsers/delimited.py` | decoding, delimiter guess, offset-keeping scanner, cells as blocks |
| `engine/exporters/delimited.py` | in-place replacement, quoting, encoding |
| `engine/core/detection/table_hints.py` | column-header hints (decision 7) |
| `engine/core/text_search.py` | linear-time search for many values at word boundaries |

* Every non-empty field is a `table_cell` block (`r2c3`, origin row, column, `C2`). A
  quoted field's block is the text between the quotes as written, with `""`.
* Malformed fields (text after a closing quote) are kept whole, so no character goes
  unscanned (property test); an unterminated quote runs to the end of the file, with a
  warning. Excel's `sep=;` line is honoured.
* The output keeps encoding, BOM, quoting, delimiter and line endings. A quote in a
  replacement is doubled inside a quoted field; a replacement that an unquoted field
  cannot hold is refused. If a replacement cannot be encoded (`█` in cp1251), the output
  is UTF-8 with a BOM, with a warning.
* Column hints: a header that *is* a keyword ("ФИО", "ИИН", "E-mail", "Телефон",
  "Аты-жөні", ...) makes plausible values below it `context` candidates (score 0.6). An
  IIN with a bad checksum in an "ИИН" column is caught this way. Off with
  `column_hints=False`.
* Speed. Identical texts are analyzed once; text without letters skips the NER models;
  propagation and verification use a word index instead of one regex per value
  (quadratic before). 5,000 rows x 6 columns with real models: 250 s -> 22 s on an
  M1 Pro, 2.3 GB peak memory (mostly the models).

### Step 3: DOCX

| Module | Responsibility |
|---|---|
| `engine/parsers/ooxml/package.py` | safe ZIP and XML reading, faithful rewriting (shared with XLSX) |
| `engine/parsers/docx.py` | blocks from every place text hides, slots, warnings |
| `engine/parsers/docx_pages.py` | about which page a paragraph is on (ADR 0031) |
| `engine/parsers/docx_format.py`, `xlsx_format.py` | how the text looks, for the review only (ADR 0032) |
| `engine/exporters/docx.py` | replacements onto XML text nodes, identity removal, thumbnail removal |

* **Departure from the plan:** python-docx is not used to read or save. Saving through
  it re-serializes every part, so untouched parts would no longer be byte-identical,
  and it does not expose deleted text, field codes or text boxes. The package is read
  and patched with zipfile + lxml; python-docx only checks that the output opens
  (part of verification).
* A block is a sequence of slots (one XML text node or attribute value each) joined by
  virtual separators for tabs and breaks. A replacement spanning several runs goes into
  the first run (its formatting) and empties the covered part of the others.
* Table cells know their row and column, and how many a merged one takes. Cells and rows
  inside content controls count too; until 0.1.5 a cell in one stopped the document from
  opening.
* A paragraph with tracked deletions also has a *previous version* block, so deleted
  text is analyzed in context. Both versions can edit the same text node; overlapping
  edits are merged into their union.
* Identity: `dc:creator`, `cp:lastModifiedBy`, `Company`, `Manager` removed; every
  `w:author` becomes "Author" (in the styles and numbering parts too, which keep
  formatting revisions), comment initials "A", `people.xml` presence info removed.
  The thumbnail (a picture of the original first page) is removed with its relationship.
* Blocking warning for binary parts that are neither images nor fonts (OLE, embedded
  files, ActiveX, macros): export needs `--allow-unsupported`, and they are kept
  unchanged.
* Verification surfaces: the re-parsed blocks plus every text node and attribute value
  of every XML part of the output.
* **Not yet:** `--accept-changes` (decision 3) - accepting deletions of paragraph marks
  needs paragraph merging; planned as a follow-up. Embedded charts' workbooks are
  binary parts, so a document with a chart needs `--allow-unsupported` until embedded
  XLSX files are anonymized with the XLSX handler (after step 4).
* Tested on synthetic documents built with python-docx plus raw XML; not yet on files
  saved by Word itself.

### Step 4: XLSX

| Module | Responsibility |
|---|---|
| `engine/parsers/ooxml/model.py` | slots, blocks and the readers DOCX and XLSX share (properties, relationships, DrawingML, other XML, authors) |
| `engine/exporters/ooxml.py` | replacements onto slots, merging, document identity and thumbnail removal |
| `engine/parsers/xlsx.py` | blocks from cells and every other place, identifiers, warnings |
| `engine/exporters/xlsx.py` | shared-string splitting, number-to-text cells, identity removal |

* Read and patched at the XML level like DOCX (decision 2). openpyxl only checks that
  the output opens; it parses through defusedxml (installed for that reason).
* **Cells** of every sheet, hidden ones included: shared strings (rich text, phonetic
  runs), inline strings, numbers (an IIN is often a number), dates stored as text, and
  cached formula results. They are table cells with sheet, row and column, so column
  hints work; the header row is the first of a sheet's first 10 rows with a recognized
  title (a caption row above the header is common; this also changes CSV and DOCX).
  Merged cells say how many rows and columns they take.
* **Formulas**: only the inside of `"..."` literals is a block (cell formulas, defined
  names, data validation, conditional formats, table formulas), so a replacement can
  never touch a reference or a function. Replacement text is escaped (`"` -> `""`).
* **Shared strings**: one string can be shown by many cells, decided per cell. Cells
  whose edits agree share the edited string; otherwise the string is split and the
  other cells point to an edited copy appended to the table.
* **Numbers** that are anonymized become inline text cells with the same style; a
  formula's cached number becomes a cached text result. Reported as an export warning,
  like changed formula literals.
* Also blocks: comments and threaded comments, headers and footers without their
  `&` codes (`&` in a replacement is escaped as `&&`), hyperlink text and targets, data
  validation prompts, filter values, table column names, text in number formats,
  shapes, charts, pivot caches, connections, external link caches, document properties,
  any other XML text.
* **Identifiers**: sheet, defined and table names are blocks; a replacement in one
  refuses the export (renaming is not in Phase 2). Rejected there, the value is kept
  and counted as kept by the reviewer.
* **Identity**: as in DOCX, plus comment authors -> "Author" (except Excel's `tc=`
  links to threaded comments), threaded-comment persons lose name, account id and
  provider, and the saved folder path (`x15ac:absPath`) and shared-workbook user name
  are removed.
* **Authors are candidates** (new block kind `author`, both formats): document,
  comment, revision authors and the manager become person candidates for review, so
  propagation finds their copies. Excel and Numbers start a comment with
  "Author name:"; found by re-exporting the fixture through Numbers, where NER missed
  a Latin name in Russian text and the name survived in the comment body.
* Warnings: hidden sheets, hidden rows or columns, comments, dates stored as numbers
  (dates of birth in them are not detected yet), pivot caches, external links, printer
  settings (binary, kept). Blocking: embedded objects and macros, unreadable VML, and a
  shared-workbook revision log.
* **Fixes to step 3**, found while moving its code into the shared module:
  * a text node reached from two blocks (a paragraph and its previous version) was
    edited twice, which corrupted text next to the replacement (`[PERSON_001]]`).
    Slots are now deduplicated by the node they point to, so edits meet and merge.
  * rewritten parts got `standalone="no"` when the original declaration had no
    `standalone` at all (lxml cannot tell them apart); declarations are now kept byte
    for byte.
* Measured: 5,000 rows x 6 columns with real models, 24 s and 1.0 GB peak (M1 Pro);
  every cell compared, 20,000 replaced, 0 unexpected changes. A workbook written by
  Numbers passed with no leaks.
* **Not yet:** dates of birth in date cells (they hold serial numbers); renaming sheets;
  embedded XLSX inside DOCX (charts) still needs `--allow-unsupported`. Tested on
  workbooks written by openpyxl (plus raw XML) and Numbers, not yet by Excel itself.

### Step 5: PDF

| Module | Responsibility |
|---|---|
| `engine/parsers/pdf.py` | character boxes, blocks from pages and every other place, warnings |
| `engine/exporters/pdf.py` | redaction, placeholders and bars, identity removal, position check |

* **PyMuPDF `>=1.26,<2`** (1.28.2 installed). PyMuPDF 2.3 (MuPDF 1.28.7) has a
  redaction bug: the gap left for a removed run omits the width of its first glyph, so
  the rest of the line shifts left (0.58 em in our fixture). PyMuPDF 2.x also pulls in
  unrelated packages (layout model, ONNX, networkx). Licence: decision 1.
* **Page text** comes from the page's content stream only (`fz_run_page_contents`):
  form-field and annotation appearances are read from their own objects instead, so
  they are not counted twice. Read on the unrotated page; every coordinate (character
  boxes, redaction areas, placeholders) is in unrotated page space. One block per text
  block of the layout analysis. Invisible text (OCR layers, render mode 3) is read too.
* Also blocks: annotation contents and subjects, form-field values and tooltips, link
  URIs, outline titles, alternate text of tagged PDFs (`/Alt`, `/ActualText`, `/E`),
  title, subject, keywords, creator and producer. Authors (document, annotations) are
  author blocks.
* **Real removal**: one redaction area per word (spaces kept: removing a space also
  removes its word spacing and shifts the line), inset 15% along the line and 25%
  across it so neighbours on tight lines stay. All areas of a page go into one
  redaction annotation as quads (PyMuPDF names each new annotation by scanning the
  others, which made dense pages quadratic: 200 pages went from 189 s to 96 s). MuPDF
  removes text and image pixels by quads, not the annotation's rectangle; a test keeps
  text and an image lying between two areas. Line art is kept. Redaction marks the
  source left unapplied are applied too (the parser warns about them).
* **Placeholders** are drawn after removal on the original baseline in Helvetica, at
  the original size or smaller to fit 95% of the removed width (warning below 4 pt);
  invisible text gets an invisible placeholder, so an OCR layer stays invisible.
  Non-Latin placeholders cannot be drawn in Helvetica and are reported. **Blackout**
  draws one solid bar per line (gaps between words closed), none for invisible text.
* **Kept text does not move**: after export every kept character is looked up again
  at its original position (1 pt tolerance); a page where one is missing or moved gets
  `pdf_layout_changed`. Added after the PyMuPDF 2.x bug above.
* **Saved** with `garbage=4`, without incremental updates: old revisions (an earlier
  title in our fixture) are gone; surfaces refuse more than one `%%EOF`.
* **Identity**: author emptied, annotation authors -> "Author", XMP and page
  thumbnails removed.
* Warnings: images not inspected, invisible text, annotations, unapplied redaction
  marks, layers (all are shown while reading, their state restored on export; this did
  not work before engine 0.1.8, see ADR 0033).
  Blocking: scanned pages (no text layer), unreadable text, embedded files,
  JavaScript. **Unreadable text is blocking, not only warned as planned**: Cyrillic in
  a font without a character map extracts as a repeated letter ("ЇЇЇ"), not as U+FFFD,
  so a page where one letter is over 30% of 20+ letters, or U+FFFD over 10% of the
  characters, refuses the export. Nothing can be detected in such text.
* **Word boundaries** now treat `_` as a separator in all formats: a name in
  `Иванов_договор.docx` (a PDF creator field) was missed.
* Measured: 200 pages, 24,000 replacements, real models: 96 s and 0.95 GB peak (M1
  Pro); verification passed, nothing left. The time is now spread over detection,
  export (placeholder drawing most of it) and reading the file, which happens three
  times (parse, export, verification).
* **Not yet:** `/ActualText` inside content streams; annotation appearance streams
  other than form fields are not rewritten, so a replaced value in one fails
  verification (fails closed); hyphenated names across lines; widget values in
  blackout mode show as dots (Helvetica has no `█`). Tested on PDFs written by
  PyMuPDF, not yet by Word, Numbers or a scanner.

### Step 6: document corpus and benchmark

| Module | Responsibility |
|---|---|
| `engine/evaluation/document_corpus.py` | documents built from the text corpus, gold values with their place, readers per place |
| `engine/evaluation/document_benchmark.py` | pipeline run, removal, extras, text and structure kept |
| `scripts/benchmark_documents.py` | the table below; `--mode blackout`, `--errors`, `--write DIR` |

* **Corpus**: each language group (en, ru, kk, mixed; negatives join their language)
  becomes a DOCX, XLSX, PDF and CSV, built in memory: 16 documents, 475 gold values.
  Samples are dealt over the places the format keeps text in; values are also copied
  where real files copy them (a chart caches its labels, a formula its result, a
  hyperlink its address). Traps: values split over runs, tracked deletions, a hidden
  sheet, an IIN stored as a number, formula and chart caches, an invisible text layer
  over an image, multi-line quoted CSV fields; Russian CSV is cp1251 with `;`. XLSX
  strings are moved into a shared-string table and caches are added, as Excel saves
  them (openpyxl writes neither). PDF text wraps where it falls, so some names and one
  phone number cross a line break.
* **Measured independently of the engine's parsers**: each place is read back from the
  output with its own reader (XML text of the parts, resolved shared strings, PyMuPDF
  page text, annotations, fields, outline, metadata), and the whole file with all its
  text, raw bytes and decoded PDF streams included.
* **Metrics**, per format: gold values removed from their place and from the whole
  file; replaced values gone from the whole file (approved removal, target 100 %);
  extras (replaced values that are no gold value); text kept (blocks read back equal
  the original with exactly the planned replacements; for PDF, words of the page found
  again within 1 pt); structure kept (DOCX paragraphs, run formatting, tables,
  sections, comments; XLSX sheets and states, sizes, widths, cell styles, number
  formats, formulas, comments, hyperlinks, charts; PDF pages, boxes, rotation, images,
  annotations, fields, outline; CSV BOM, encoding, line endings, delimiter, fields per
  row). Negative controls check that a removed PDF word and a changed run are noticed.
* **Found and fixed by the benchmark:**
  * a greeting in one language before a paragraph in another ("Dear Anna Petrova,"
    blank line, Russian text) was one "sentence" to the language splitter, read as
    Russian: the English name was missed and "Высылаю" taken for a name. A blank line
    now ends a sentence (a single line break does not: in PDF text it is a wrapped
    line). It showed up in XLSX and CSV, where a whole sample is one cell.
  * a phone number wrapped over two PDF lines (`+7 775\n123 45 67`) was not found,
    neither by detection nor by the verification scan. A number written with `+` may
    now cross one line break; without `+` it may not ("2025\n100 000" are two
    numbers).
* Measured 2026-12-22, real models, no review (every detection replaced):

  | | docs | verified | gold | removed | approved removed | extras | text kept | structure kept |
  |---|---|---|---|---|---|---|---|---|
  | placeholder | 16 | 16 | 475 | 100 % | 100 % | 0 | 100 % | 100 % |
  | blackout | 16 | 16 | 475 | 100 % | 100 % | 0 | 100 % | 99.6 % |

  Before the two fixes: 99.6 % removed (a name in a hidden sheet, the wrapped phone)
  and 2 extras. Blackout's only structure change is the cp1251 CSV, rewritten as UTF-8
  with a BOM because `█` is not in cp1251 (with a warning). About 0.2 s per document,
  1.2 s for DOCX (M1 Pro).
* **What this does not show.** The corpus was written alongside the heuristics and the
  fixes above were made on it, so 100 % says the corpus passes, not that quality is
  100 %. The documents are built by python-docx, openpyxl and PyMuPDF, not by Word,
  Excel or a scanner. A held-out corpus written by someone else, and real files, are
  still needed before quoting numbers.
* Tests (`tests/documents/test_document_corpus.py`): every document verified, every
  replaced value gone, deterministic identifiers 99 %+, names (en, ru) and traps 90 %+
  as regression floors, text and structure kept, blackout verified; Kazakh names with
  the real model when it is installed.

### Step 7: report and ADRs

| Module | Responsibility |
|---|---|
| `engine/core/pipeline/report.py` | `DocumentReport`, warning kinds, `build_document_report` |
| `engine/core/pipeline/files.py` | `write_report` (atomic, never overwritten without `--force`) |
| `docs/adr/` | ten decision records, Phase 1 and 2 |

* **Report** (ADR 0010): hashes and sizes of source and output; blocks inspected by
  kind, with pages, sheets and parts counted; detections by type, method, status and
  kind of place; replacements; human review (`none`, `partial`, `complete`); warnings
  by kind; verification; the statement that automatic detection is never complete. No
  values, file names or sheet names.
* **Warning kinds**: *not inspected* (embedded content, images, JavaScript, scanned
  pages, unreadable text, external links, printer settings, a shared-workbook log;
  every blocking warning), *detection limited* (Kazakh NER missing, date cells, guessed
  encoding, unterminated quote, placeholder-like text), *worth a look* (comments,
  hidden text, sheets, rows, tracked changes, invisible text, layers, annotations,
  unapplied redaction marks, pivot caches), *changed by the export* (identity and
  thumbnails removed, numbers to text, formula literals, encoding, PDF layout and
  placeholder size). Every code the engine emits has a kind (test).
* **CLI**: `anonymize` and `process` print the report in these sections and write it
  as JSON with `--report FILE`, also when nothing is exported (verification failed,
  or the export refused); the output hash is set only when the output passed.
* Tests: no gold value, file name or sheet name in the report of any corpus document;
  review states; a refused export; the CLI cases.

## After Phase 2: fixes from a real CV

The first real document run through `process` (a CV exported from a job site as PDF)
had every personal value removed, but 20 false person names: technology names in
skills lists (Docker, Node.js, Git, "Docker␣␣␣␣React Native" across two tag boxes),
spread further by propagation ("React"), a month in a date ("Март 2023") and a label
("Гражданство: Казахстан"). Skills lists are mostly Latin, so they are read as English,
and the English model tags list items as names.

* **Name filter** (`engine/core/detection/name_filter.py`): NER person spans are dropped
  before propagation when no name has that form: digits or `: / @ ( ) « »` inside, a dot
  inside a word ("Node.js", not "А.В."), a layout gap of 3+ spaces or a tab, a month
  next to a day or a year (ru, kk with case endings, en), or nothing but technology
  names from a short list (words that are also names, like Ruby or Julia, are not in
  it). On the CV: 26 detections, 20 false, down to 7, 2 false ("Geodesy" twice; a city
  is still tagged as a person, kept, as it is personal data too). Both benchmarks stay
  at 100 %; `ru-cv-01`, a synthetic CV, is in the corpus.
* **One decision per value**: `a` / `r` in `review` decide every pending occurrence of
  the same text and type (`a1` / `r1` one only); `--approve-text` / `--reject-text` do
  it in batch. Before, "React" had to be rejected once per occurrence.
* **Still missing** on that CV: the date of birth and employer names, as these
  categories do not exist yet (CLAUDE.md section 2).

## Steps

1. Core: IR v2, interfaces, format registry, format detection by content (not by
   extension), TXT on the new interfaces, CLI dispatch by format.
2. CSV: own scanner that keeps raw offsets, so the output is byte-identical outside the
   replaced spans. Encoding UTF-8 (BOM) -> UTF-16 (BOM) -> cp1251 with a warning.
   Delimiter `,` `;` or tab.
3. DOCX: all story parts. Replacement inside runs, keeping formatting when a value spans
   several runs. Metadata clean-up. Safe ZIP and XML reading.
4. XLSX: all sheets including hidden ones. Shared and inline strings, rich text,
   string literals in formulas, cached formula values, comments, hyperlinks, metadata.
   Written by patching XML parts in place (see decisions).
5. PDF: text with character boxes, real removal with `apply_redactions`, metadata and
   XMP, annotations, form fields, outline, links, embedded files. Saved without
   incremental updates.
6. Document corpus and benchmark: synthetic PDF/DOCX/XLSX/CSV generated from the text
   corpus, including traps (a name split across runs, deleted tracked text, a hidden
   sheet, a chart cache, a PDF with an invisible text layer). Redaction completeness and
   formatting preservation metrics.
7. Report and docs: per-document report (found, not inspected, warnings); ADRs.

### Where text hides

* **DOCX**: body and nested tables; all headers and footers (first, even, per section);
  footnotes and endnotes; comments and their authors; text boxes, twice (the VML
  fallback keeps a copy); fields (`HYPERLINK "mailto:..."`); content controls; hidden
  text (`w:vanish`); image alt text; relationship targets (`mailto:`); tracked insertions
  and deletions (`w:delText` is still in the file), revision authors, `people.xml`;
  `core.xml`, `app.xml`, `custom.xml`.
* **XLSX**: cell values; string literals in formulas; cached formula values (`=A1` keeps
  a copy of A1); comments and threaded comments and their authors; hyperlink targets;
  print headers and footers; defined names; data validation lists; chart and pivot
  caches (copies of cell data); metadata.
* **PDF**: page text including invisible text (OCR layers); annotations; form field
  values; outline; link URIs; metadata and XMP; embedded file names; JavaScript; old
  content in incremental updates.

### Export verification

1. **Re-parse.** The exported file is parsed again and the Phase 1 checks run on it: no
   replaced value remains, and a fresh deterministic scan finds no unreviewed identifier.
2. **Whole package.** DOCX/XLSX: every XML part, all text nodes and attribute values,
   including parts the parser does not understand. PDF: page text, annotations,
   metadata, outline, and no incremental updates. An unknown copy of a value fails the
   export.
3. **Preservation.** DOCX/XLSX: untouched parts are byte-identical. PDF: text outside the
   replaced spans is unchanged; page count and sizes are the same. CSV and TXT:
   byte-identical outside the replaced spans.

### Parsing untrusted files

ZIP limits (entry count, uncompressed size, compression ratio); XML without DTDs or
external entities and without network; password-protected files refused; size and page
limits.

## Decisions

1. **PyMuPDF (AGPL-3.0 or commercial licence from Artifex)** for PDF. Alternatives are
   much weaker at real text removal. The licence must be settled before the product is
   distributed (ADR 0007).
2. **XLSX is written by patching XML parts in place**, not saved by openpyxl. openpyxl
   drops what it does not understand (shapes, some Excel extensions), which would break
   "do not destroy workbook structure". openpyxl still reads the workbook structure and
   checks that the output opens. This departs from the literal stack in CLAUDE.md; ADR
   0006 records it (DOCX too).
3. **Tracked changes are kept**; both inserted and deleted text are anonymized.
   `--accept-changes` accepts all changes instead.
4. **Metadata**: identity fields (author, last modified by, company, manager, revision
   and comment authors) are removed by default; authors become "Author". Text fields
   (title, subject, keywords, description) go through detection and review.
5. **Embedded content**: images are reported as not inspected (OCR is Phase 4).
   Embedded documents (OLE), macros and macro-enabled files are refused unless
   `--allow-unsupported`, which lists them in the report as not inspected.
6. **Scanned PDFs**: pages without a text layer are detected, and the export is refused
   with an explanation. OCR is Phase 4.
7. **Column-header hints** for CSV/XLSX: a column titled "ФИО", "Name", "Аты-жөні",
   "ИИН", "Email", "Телефон" and similar makes its values candidates of that type, for
   review. A small fixed list in Phase 2.

## Risks

* Names in table cells have no context; NER recall is weak there (hence decision 7).
* Large workbooks: NER per cell is slow. Identical values are analyzed once; empty and
  numeric cells are skipped.
* PDF: hyphenation across lines and odd text order can hide names from NER. Measured on
  the corpus, not promised.
* PDF fonts without ToUnicode extract as garbage; detected (many U+FFFD, or one letter
  repeated) and the export is refused.
* `apply_redactions` can catch neighbouring characters on tight lines; visible in the
  preservation metric and warned.
* A placeholder may not fit the space of a short name in a PDF: the font shrinks to a
  minimum, then a warning.

## Left after Phase 2

* **Licence** of PyMuPDF (AGPL-3.0 or commercial) before distribution.
* **Real files**: tested on documents written by python-docx, openpyxl, PyMuPDF and a
  Numbers re-export; not yet on files saved by Word, Excel, scanners or PDF printers.
  A held-out corpus written by someone else is needed before quoting quality numbers.
* DOCX `--accept-changes` (decision 3); embedded XLSX inside DOCX (charts) still need
  `--allow-unsupported`.
* Dates of birth in XLSX date cells (they hold serial numbers).
* PDF: `/ActualText` inside content streams; appearance streams of annotations other
  than form fields (a replaced value there fails verification, closed); names hyphenated
  across lines.

## Not in Phase 2

OCR (Phase 4); PPTX and ODT; renaming XLSX sheets (a sheet name with a person's name
refuses the export, because every reference in formulas would have to be rewritten);
placeholder mapping storage (Phase 5); the desktop application (Phase 3).
