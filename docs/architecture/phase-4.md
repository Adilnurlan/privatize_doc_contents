# Phase 4: multilingual support

Status: plan approved by the project owner on 2026-12-23; steps 1 to 7 done.

The order is measurement first, improvements after: every change is backed by numbers
per language and per entity type. The existing text corpus (216 annotations, 100 %) was
written alongside the rules, so its score says the corpus passes, not what quality is.

## Plan

1. **Measurement before changes.** An evaluation of Russian name recognition on a public
   dataset (downloaded with the owner's consent, not stored in the repository), like the
   KazNERD one for Kazakh. A generator of synthetic documents (contracts, forms, CVs in
   Russian, Kazakh, English and mixed) with invented, randomized values and a held-out
   part that is not looked at while rules are tuned. Baseline numbers per language and
   entity type.
2. **Russian NER.** Candidates compared on the public dataset and the generated
   documents: spaCy `ru_core_news_md` (current), `ru_core_news_lg`, Slovnet (Natasha),
   and the installed XLM-R tried on Russian. Chosen by recall on names; an ADR.
3. **Inflected forms and initials.** "Иванов" / "Иванову", "Сәрсенбаев" /
   "Сәрсенбаевтың", "Ким Александр Викторович" / "Ким А.В." get one placeholder and are
   found by propagation: Russian lemmas (pymorphy3), Kazakh case endings by rules.
   (The owner chose own rules over pymorphy3: [ADR 0015](../adr/0015-name-forms-by-rules.md).)
4. **Kazakh.** XLM-R measured on Kazakh contracts and forms, not news. Kazakh in the Latin
   alphabet (2021) is detected, transliterated to Cyrillic for NER and addresses, and the
   spans mapped back.
5. **Country-specific identifiers**, with checksums where they exist. Russia: passport,
   SNILS, INN (10 and 12 digits), OGRN / OGRNIP, 20-digit accounts and 9-digit BIKs.
   Kazakhstan: ID card and passport numbers, IINs written with spaces.
6. **OCR of scanned PDF pages.** The engine is chosen on a synthetic benchmark (rendered
   pages in the three languages, with noise and skew; character error rate per language
   and completeness of removal): Tesseract (official Kazakh data, a system program) or
   PaddleOCR models on ONNX Runtime (RapidOCR; Kazakh letters to be checked). Text with
   boxes enters the IR, values are cut out of the image (pixels removed, not covered),
   the output is checked by OCR again. Low OCR confidence gives a warning and requires
   manual review; the desktop application shows it. Processed scans no longer block the
   export.
7. **OCR of images inside documents and of image files** (PDF, DOCX, XLSX images; PNG and
   JPEG as a new format): detection and blanking of the found areas in the image. Last.
8. **Mixed documents and closing.** Languages mixed within a paragraph; the final
   benchmark per language and entity type; documentation.

## Decisions of the plan

* OCR engine: chosen after the comparison in step 6, not before.
* OCR scope: scanned PDF pages first (step 6); images in documents and image files last
  (step 7).
* Countries for identifiers: Kazakhstan and Russia.
* Russian evaluation data: a public dataset whose license allows evaluation, named with
  its license in step 1, downloaded only with the owner's approval and never committed.
* Order: 1 to 8 as above.
* Downloads happen once, at installation (a Russian model, the OCR
  engine and its language data); processing stays offline. Every license is checked
  before a dependency is added.

## Step 1: measurement

| Module | Role |
| --- | --- |
| `engine/evaluation/generator.py` | synthetic contracts, applications, CVs, letters; exact gold |
| `scripts/benchmark.py --generated dev\|held-out` | the corpus table on generated samples |
| `scripts/eval_russian_ner.py` | PERSON on FactRuEval-2016 (exact, overlap, coverage) |
| `tests/multilingual/test_generator.py` | the gold is checked, not trusted |

### The generator

Sixteen templates: four kinds (contract, application form, CV, letter) in Russian,
Kazakh, English and mixed (a bilingual Kazakh / Russian contract, a Russian form with
English fields, a Kazakh CV with Russian and English parts, an English e-mail quoting a
Russian message with a Kazakh greeting). Values are drawn from pools of names, cities,
streets and organizations; names appear in the cases documents use them in
(`ru_case`: "в лице директора Сапарова Ержана Болатовича", "Копию направить Степанову
Р.А."; `kk_case`: "Асқар Сәрсенбаевтың", "Нұрланова Балжанға"), with initials, in Latin
letters ("Gulnara Iskakova"), as "Last, First". Kazakh people have both spellings
("Сәрсенбаев Асқар Нұрланұлы" / "Сарсенбаев Аскар Нурланович"), so the bilingual contract
names the same person twice.

Gold follows the corpus conventions (`tests/fixtures/corpus/README.md`). The tests check
what a wrong gold would break: identifiers pass the recognizers' validators (IIN, BIN,
IBAN, Luhn), phone numbers are allocated numbers in libphonenumber, every occurrence of a
gold string is gold, spans are clean and do not overlap, the declension and the Kazakh
endings against known forms.

**Dev and held-out.** Every pool is split in two by position; `dev` draws from one half,
`held-out` from the other, with a different random stream. A test checks that no name
word of the held-out split appears in dev (it found "Thomas", a first name in one half and
a surname in the other). `--errors` is refused for held-out: its errors are not looked
at, so rules are not tuned to it. The templates are shared, so held-out measures new
values in known phrasing, not new phrasing.

### Baseline (2026-12-23, 25 samples per language and kind, 400 per split)

Exact-match F1 / character coverage, from `scripts/benchmark.py --generated … --count 25`.

| | dev PERSON | held-out PERSON | held-out, all types |
| --- | --- | --- | --- |
| ru | 95.7 % / 95.9 % | 95.9 % / 95.3 % | |
| kk | 99.3 % / 99.0 % | 100 % / 100 % | |
| en | 79.3 % / 85.9 % | 76.9 % / 86.7 % | |
| mixed | 91.0 % / 87.6 % | 90.5 % / 85.7 % | |
| all | 92.0 % / 92.8 % | 91.6 % / 92.4 % | 96.3 % / 97.5 % |

IINs, BINs, IBANs, cards, e-mails, IP addresses and dates of birth: 100 % on both splits.
Addresses: 100 % dev, 99.7 % held-out (one of 325). Phones: 100 % recall. Organizations:
100 % overlap, 96 % exact (below).

Where names are missed (dev; held-out is scored only):

* **English** (en, mixed): "Last, First" ("Roberts, Mark": only "Mark" found), a middle
  initial ("Sophie B. Martin" missed), the possessive ("Jessica Turner's" includes "'s":
  removed, but the exact span differs), a first name alone in a greeting ("Hi Andrew,").
* **Names in Latin letters** of Kazakh and Russian people ("Gulnara Iskakova",
  "Sergey Novikov") next to Cyrillic text: mostly missed.
* **Russian names in an English or mixed line** ("Степанова Галина Александровна" in an
  English e-mail, "ФИО:" in a bilingual form): often only "Имя Отчество" is found.
* **Russian, inflected**: Kazakh women's names in the genitive ("Рахимовой Айгерим
  Бауржановны", 7 of 25 forms), -ская / -ский surnames ("Покровской Галины Максимовны"),
  initials before an inflected surname ("К. А. Морозовой"), a full name alone on the
  first line of a CV.
* **Kazakh**: a front-vowel surname in the dative ("Данияр Әлиевке", 5 of 25 forms).
* **Other**: a Kazakh date of birth ("Туған күні: 13.10.1964") also detected as a phone
  number (one extra); "Inc." found without its full stop (exact 83 % for English
  organizations; nothing is left).

Steps 2 to 4 work on these. The numbers describe the generated documents, not real ones.

### Russian public dataset

**FactRuEval-2016** (Dialogue Evaluation, MIT license,
https://github.com/dialogue-evaluation/factRuEval-2016): news and analytical texts with
Person, Org and Location mentions; `devset` for tuning, `testset` only scored. NEREL was
excluded (no license in its repository), Collection5 too (license not found).
`scripts/eval_russian_ner.py` reads the documents, the tokens, the spans and the Person
mentions. It checks every token against the text at its offset and every span against
its first and last token, so a misread format stops the script instead of giving wrong
numbers. (The check first compared a span with the joined texts of its listed tokens; the
devset has spans such as "Жан-Мари Ле Пен" whose hyphenated part was split into tokens
added later and not listed, so the ends are checked instead.)

Downloaded with the owner's consent on 2026-12-23 (commit `dfe9623`, outside the
repository). Gold mentions are made of surnames, names, nicknames and patronymics.

| FactRuEval-2016, PERSON | documents | gold | exact P | exact R | F1 | overlap R | coverage |
| --- | --- | --- | --- | --- | --- | --- | --- |
| devset | 122 | 741 | 91.0 % | 91.1 % | 91.0 % | 94.3 % | 94.2 % |
| testset | 132 | 1387 | 90.8 % | 90.1 % | 90.4 % | 93.6 % | 94.8 % |

`ru_core_news_md`, as the engine uses it (whole documents, propagation on), 64 ms per
document. News names public people; documents name private ones in other places
(headers, signatures, tables), which the generated documents cover. Step 2 compares the
Russian candidates on both.

## Step 2: Russian NER

Decision and the full table: [ADR 0014](../adr/0014-russian-names-xlmr.md). Russian names
now come from the XLM-R KazNERD model installed for Kazakh; spaCy `ru_core_news_md` is
the fallback when the model is missing.

| Module | Change |
| --- | --- |
| `engine/recognizers/kazakh/xlmr_ner.py` | the ONNX session in `_Model`, shared; `for_language` |
| `engine/config.py` | `xlmr_languages` (Kazakh and Russian by default, nothing else) |
| `engine/core/detection/analyzer.py` | XLM-R loaded first; spaCy for the languages it does not serve |
| `engine/evaluation/factrueval.py` | the FactRuEval reader, out of the script, with tests |
| `scripts/compare_russian_ner.py` | each candidate inside the engine, one process each |
| warning `ru_ner_fallback` | Russian on spaCy because XLM-R is missing (`allow_degraded`) |

Candidates were downloaded with the owner's consent (Slovnet 0.6.0, Navec 0.10.0, both
MIT, model files outside the repository; `ru_core_news_lg` 3.8.0, MIT). None is a
dependency of the project: they are installed in the development environment only.

After the change (`scripts/benchmark.py --generated … --count 25`), PERSON exact F1 /
coverage:

| | before, held-out | after, dev | after, held-out |
| --- | --- | --- | --- |
| ru | 95.9 % / 95.3 % | 99.8 % / 99.9 % | 100 % / 100 % |
| kk | 100 % / 100 % | 100 % / 100 % | 100 % / 100 % |
| mixed | 90.5 % / 85.7 % | 94.8 % / 91.8 % | 94.2 % / 90.4 % |
| en | 76.9 % / 86.7 % | 79.3 % / 85.9 % | 76.9 % / 86.7 % |
| all | 91.6 % / 92.4 % | 94.4 % / 95.5 % | 93.8 % / 95.2 % |

All types, held-out: 96.3 % → 97.1 % F1. The hand-written corpus stays at 100 %.
Analysis takes 115 ms per generated sample instead of 64. English is untouched (step 2
is Russian); mixed documents still lose names in Latin letters and Russian names in
English lines (steps 3, 4 and 8).

The end-to-end tests found a race in the desktop application: React mounts components
twice in development, and a drop that arrived while the first drag-and-drop listener was
still being removed was handled twice (two cards for one file). A cleaned-up listener now
ignores events; without the fix the test failed 4 runs of 4, with it 3 full runs passed.

## Step 3: inflected forms and initials

Decision and its reasons: [ADR 0015](../adr/0015-name-forms-by-rules.md). The forms of
names come from rules, not pymorphy3. A person keeps one placeholder across the forms of
their name, and two people never share one.

| Module | Change |
| --- | --- |
| `engine/core/detection/person_names.py` | new: readings of a name (surname, first name, patronymic, initials, sex, case), `same_person`, `other_forms`, `surname_forms`, `kazakh_forms` |
| `engine/core/detection/propagation.py` | the other forms of a found name are searched for (`propagated-form`); the surname alone in its cases as a part |
| `engine/core/anonymization/placeholders.py` | names grouped into people (`_person_keys`) before numbering |
| `engine/evaluation/consistency.py` | new: splits (one person, several placeholders) and merges (one placeholder, several people) |
| `engine/evaluation/generator.py` | every name knows its person (`Sample.people`); the people of a sample differ in first name and surname |
| `scripts/benchmark.py` | `--placeholders` |

Measured with the same generator before and after (`--count 25`):

| | split before | split after | merged |
| --- | --- | --- | --- |
| held-out | 93.8 % | 12.3 % | 0 % both |
| dev | 94.1 % | 18.8 % | 0 % both |

Russian, Kazakh and English documents are at 0 % splits on both splits. What is left is
in mixed documents: one person written in two spellings (step 4). PERSON detection and
analysis time are unchanged within noise.

## Step 4: Kazakh

Decision and figures: [ADR 0016](../adr/0016-kazakh-latin.md). Kazakh in the Latin
alphabet (2021 and 2018 versions, the owner's choice) is recognised as Kazakh. It is read
through a Cyrillic transliteration, and the spans are moved back to the Latin text. Names
compare across Cyrillic, Kazakh and Russian spellings and Latin letters.

| Module | Change |
| --- | --- |
| `engine/core/kazakh_latin.py` | new: telling Kazakh Latin from English, the version, transliteration both ways with offsets |
| `engine/core/detection/language.py` | Latin sentences can be Kazakh; a Latin sentence with no sign of either language takes its neighbours' |
| `engine/core/detection/analyzer.py` | a Kazakh Latin run: identifiers as written, the rest in its transliteration |
| `engine/core/detection/person_names.py` | `skeleton`; Kazakh and passport-style Latin names read in Cyrillic; forms written back in Latin |
| `engine/core/anonymization/placeholders.py` | people grouped by skeleton |
| `engine/evaluation/generator.py` | `kk-latn`: the Kazakh templates in Latin letters |
| `scripts/eval_kazakh_ner.py` | `--latin 2021|2018 [--transliterate]` |
| `apps/desktop/src/strings.ts` | the languages text of the settings screen |

XLM-R on Kazakh contracts and forms in Cyrillic, measured since step 1 on generated
documents, stays at 100 % on names (dev and held-out). These are documents of this
project's own templates; KazNERD (news and other texts) is the independent check.

Held-out, before and after: names in Kazakh Latin F1 28.9 % → 98.9 %. Splits in all
languages fell from 21.4 % to 2.4 %, and merges stayed at 0 %. All types F1 86.4 % →
97.8 %.

The spaCy `ru_core_news_lg` measurement promised in step 2 is in ADR 0014. Its first run
found nothing: the engine mapped NER labels only for the pipelines in its registry. That
is fixed in `nlp_engine.py`.

## Step 5: country-specific identifiers

Decision and figures: [ADR 0017](../adr/0017-country-identifiers.md). As the owner
approved: a type of its own for each identifier, all on by default; the Russian БИК in
`BIC`, off by default; numbers without a check digit only under a label.

| Module | Change |
| --- | --- |
| `engine/recognizers/russian/identifiers.py` | new: check digits of ИНН, СНИЛС, ОГРН / ОГРНИП, the account key, БИК; labels |
| `engine/recognizers/russian/{inn,snils,ogrn,passport,bank_account}.py` | new recognizers |
| `engine/recognizers/kazakh/id_documents.py` | new: ID card and passport numbers |
| `engine/recognizers/kazakh/identifiers.py` | IINs and BINs in groups; the closer of an "ИНН" and an IIN or BIN label |
| `engine/recognizers/base.py` | `label_gap`: how close a label is |
| `engine/recognizers/common/phone.py` | no phone right after the label of another identifier |
| `engine/recognizers/common/bic.py` | the Russian БИК and correspondent account |
| `engine/core/detection/table_hints.py` | headers of the new types; an account column typed per value |
| `engine/core/anonymization/placeholders.py`, `engine/core/pipeline/review.py`, `engine/core/verification/residual.py` | the new types compared by their digits |
| `engine/evaluation/generator.py` | kind `ids`: personnel forms of Kazakhstan and Russia in every language |
| `apps/desktop/src/strings.ts` | names of the new categories |

Held-out, before and after: the new identifiers 0 % → 100 % (P and R), IINs 85.4 % →
100 % recall (groups), phone precision 97.4 % → 100 % (passports were read as phones),
all types F1 94.6 % → 98.0 %. Dev is the same: 100 % on every identifier.

## Step 6: OCR of scanned PDF pages

Decision and figures: [ADR 0018](../adr/0018-ocr-tesseract.md). Both candidates were
installed with the owner's approval and measured on generated scans; Tesseract with the
`kaz`, `rus` and `eng` models was chosen (RapidOCR loses the Kazakh letters on scans).

| Module | Change |
| --- | --- |
| `engine/ocr/base.py` | new: words with boxes and confidence, the engine interface |
| `engine/ocr/tesseract.py` | new: Tesseract through stdin/stdout, TSV, macOS sandbox without network or writes |
| `engine/ocr/__init__.py` | new: the installed engine (or none), results cached by image hash |
| `engine/parsers/pdf.py` | scanned pages read with OCR into blocks; review when unsure; output pages read again |
| `engine/exporters/pdf.py` | OCR text removed from the image pixels, with a margin |
| `engine/formats.py`, `engine/cli/main.py` | the engine wired in; `doctor` shows OCR |
| `engine/core/pipeline/report.py`, `apps/desktop/src/{warnings,strings}.ts` | the OCR warnings |
| `scripts/install_ocr_models.py`, `scripts/benchmark_ocr.py` | models from a pinned commit; the benchmark |

Tests run with OCR off unless marked `ocr` (`tests/conftest.py`): an OCR stand-in that
reads a word only while its pixels look as in the source checks the parser and exporter
(`tests/documents/test_pdf_ocr.py`), the real engine reads, anonymizes and re-checks a
Kazakh scan (`tests/documents/test_ocr_tesseract.py`).

Held-out: values found after OCR 85.4 % (clean) and 81.5 % (poor scans) against 88.8 % on
the true text; Kazakh letters 99.1 % and 95.7 %; 0.9 to 1.4 s per page.

## Step 7: OCR of images inside documents and of image files

Decision: [ADR 0019](../adr/0019-text-in-images.md). What is read:

* PNG and JPEG files, a new format (`image`);
* PNG and JPEG parts of DOCX and XLSX;
* image objects on PDF pages that have text.

Each OCR paragraph is an `image_text` block. Values are removed from the pixels: in a
DOCX or XLSX the image part is replaced, and in a PDF the image object is rewritten
before the page redaction. Every image is written without its metadata. No new
dependency: PyMuPDF decodes and draws, numpy edits the pixels.

| Module | Change |
| --- | --- |
| `engine/ocr/images.py` | new: decoding as shown (EXIF orientation, transparency, CMYK), OCR of a picture, cutting values out, encoding, lossless metadata removal |
| `engine/ocr/layout.py` | new: OCR words as blocks with a box per character, and a value's areas (shared by scans and images) |
| `engine/ocr/image_text.py` | new: one image into blocks, the counts and warnings, rewriting an image |
| `engine/ocr/tesseract.py` | unsure words cut out and read again (`eng`, then all languages) |
| `engine/parsers/image.py`, `engine/exporters/image.py` | new: image files |
| `engine/parsers/ooxml/model.py`, `engine/exporters/ooxml.py`, DOCX and XLSX parsers and exporters | image parts read; parts replaced on export |
| `engine/parsers/pdf_images.py` | new: PDF image objects read with their soft mask, rewritten in place, metadata removed |
| `engine/parsers/pdf.py`, `engine/exporters/pdf.py` | images on pages with text read once each; rewritten before the page redaction |
| `engine/formats.py`, `engine/core/document_ir/models.py` | the `image` format, the `image_text` block kind |
| `engine/core/pipeline/report.py`, `apps/desktop/src/*` | the new warnings, PNG and JPEG in the file dialog, the block label |

Tests:

* `tests/documents/test_images.py` uses an OCR stand-in that reads a word only while its
  pixels look as they did in the source. It covers:
  - orientation, metadata removal, blackout on transparent images and placeholders;
  - image files, DOCX, XLSX and PDF images;
  - the order of image rewriting and page redaction;
  - verification by reading the output again.
* `tests/documents/test_ocr_tesseract.py` runs the real engine on a coloured form, as a
  PNG file and inside a PDF page with text: it reads the form, anonymizes it and checks
  the output again.

OCR benchmark run again (unsure words are now read a second time). Held-out: values found
85.0 % (clean) and 81.7 % (poor scans), against 85.4 % and 81.5 % before; the same 12 %
of pages are flagged; 1.2 to 1.8 s a page instead of 0.9 to 1.4.
