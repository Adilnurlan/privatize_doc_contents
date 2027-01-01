# Privacy Engine

Hides personal and confidential information in your documents before you send them to an AI
service or to anyone else. **Everything happens on your own computer**: no document, no
name found in it and no table of replacements is sent anywhere.

![The review: the page as it is on the left, as it will be in the file on the right](docs/images/review.png)

*An invented contract. On the left the page as it is, on the right as it will be in the file.*

* **Documents:** PDF, Word (DOCX), Excel (XLSX), CSV, plain text, PNG and JPEG images; scans
  are read with OCR.
* **Languages:** English, Russian and Kazakh, also mixed in one document.
* **What it finds:** names, phones, e-mails, addresses, dates of birth, IIN, BIN and other
  identifiers of Kazakhstan and Russia, bank accounts and cards, IP addresses, companies, QR
  codes. [The full list](#what-it-detects).
* **You decide:** every value found is shown, and can be kept, changed or added to. Signatures
  and stamps are painted over with the mouse.
* **Removed, not covered:** the text is cut out of the file, and the result is searched again
  before it is written.
* **There and back:** the names can be put back into the AI's answer.

**No program finds everything.** Look through the result before you share it. What was
measured, and where it is weak: [quality and security report](docs/security/mvp-security-report.md).

## Try it

There is no ready installer yet: the program is built from its source, with a terminal.

You need:

* a **Mac with Apple silicon** and macOS 11 or later. The program was made and tested there.
  On Windows 11 the engine works, and the window from the source: see
  [Windows](#windows). Linux was not tried;
* [uv](https://docs.astral.sh/uv/getting-started/installation/) (it brings the right Python);
* for the window: [Node.js](https://nodejs.org) 22. That is enough to open it in a browser; the
  application also needs [Rust](https://rustup.rs) and Apple's command line tools
  (`xcode-select --install`);
* about 3 GB of free disk for the engine and its models, and several more to build the
  application.

**1. The engine**

```bash
git clone https://github.com/Adilnurlan/privatize_doc_contents.git
cd privatize_doc_contents
uv sync
```

**2. The models**, once: 616 MB, for names and for reading scans. If the download breaks off,
run it again and it goes on from there:

```bash
uv run python scripts/download_models.py
```

Every file is checked against a sum fixed in the engine. Nothing about you or your documents is
sent. Other ways to get the models: [below](#the-models-in-other-ways).

**3. Reading scans and pictures** (optional, needs [Homebrew](https://brew.sh)). Without it,
scans and image files are refused:

```bash
brew install tesseract
```

**4. Check, and try it on an invented contract:**

```bash
uv run privacy-engine doctor                               # ends with "ok"
uv run privacy-engine process docs/manual-testing/contract.txt -o contract.hidden.txt
cat contract.hidden.txt
```

**5. The window** (in Russian). The short way, in your browser:

```bash
cd apps/desktop && npm install && npm run build:web && cd ../..
uv run privacy-engine web    # opens the browser; Ctrl+C stops it
```

The page comes from your own computer and answers only there. But extensions of your browser can
read it, and so the documents: for real ones take the application, or a browser profile without
extensions. More: [in a browser](#in-a-browser).

Or as an application, which needs Rust too:

```bash
cd apps/desktop
npm install
npm run tauri dev            # the first start takes a few minutes
```

![The first screen: drop files here, and what was found in them](docs/images/dashboard.png)

After these steps the internet is not needed any more. To make a `.app` you can start without a
terminal, see [Building the application](#building-the-application-macos-apple-silicon).

### The models in other ways

**From another computer**, as one file, without the internet:

```bash
uv run privacy-engine models pack privacy-engine-models.tar      # where they are installed
uv run privacy-engine models install privacy-engine-models.tar   # every file checked
```

The file `privacy-engine-models.tar` of the release `models-1` on GitHub is the same one:
download it in a browser and install it with the second command.

**From their sources.** This downloads 2.3 GB, needs about 8 GB of free disk and makes the model
for names itself:

```bash
uv sync --group export
uv run --no-sync python scripts/export_kazakh_ner.py
uv sync                      # removes what only this step needed
uv run python scripts/install_ocr_models.py                      # 38 MB, for scans
```

The original stays in `~/.cache/huggingface` and is not needed any more.

### Windows

The engine (the command line, the local API and the SDKs), and the window started from the
source. The installer and the system's own wall against the network are not there yet
([ADR 0042](docs/adr/0042-engine-on-windows.md)). In PowerShell:

```powershell
winget install astral-sh.uv
winget install tesseract-ocr.tesseract                     # optional, for scans
git clone https://github.com/Adilnurlan/privatize_doc_contents.git
cd privatize_doc_contents
uv sync
uv run python scripts/download_models.py                   # 616 MB, once
uv run privacy-engine doctor                               # ends with "ok"
```

The other ways to get the models are the same as above. The data folder is
`%LOCALAPPDATA%\privacy-engine`, the key is in the Windows Credential Manager. If your user name
has letters that Windows' old code page lacks (Kazakh ones on a Russian Windows), Tesseract
cannot open its models there: `doctor` says so, and what to set.

For the window in a browser: [Node.js](https://nodejs.org) 22, then the two commands of step 5
(in the older PowerShell 5 type them one by one, without `&&`). This way was not tried on Windows
yet. For the application: also [Rust](https://rustup.rs) and Visual Studio Build Tools with
"Desktop development with C++". Then `cd apps/desktop`, `npm install`, `npm run tauri dev`.

## How far it is

Version 0.10.5. It works from end to end: the engine, the window, a local API and SDKs for
Python and TypeScript. The engine blocks the network for itself, and on macOS the window
starts it in the system's sandbox, where the kernel refuses every connection but answers on
this computer. Plans and what was built: `docs/architecture`; why it is built so:
[`docs/adr`](docs/adr/README.md); releases: `docs/release-checklist.md`.

## What it detects

| Type | How |
|---|---|
| `KZ_IIN` | 12 digits, checksum + birth-date validation; also in groups (`900101 300126`, `9001 0130 0126`) |
| `KZ_BIN` | 12 digits, the IIN checksum, a legal-entity type digit, a real month |
| `KZ_IBAN` | ИИК / ЖСК: `KZ` + 18 characters, ISO 13616 mod-97 check, spaced or not |
| `PAYMENT_CARD` | Luhn check and an issuer's first digit; masked forms (`**** 1234`) after a card label |
| `PHONE_NUMBER` | `phonenumbers`, Kazakhstan / US / UK formats, any `+` international |
| `EMAIL_ADDRESS` | structural validation, internationalized domains |
| `IP_ADDRESS` | IPv4 / IPv6 via `ipaddress` |
| `PERSON` | XLM-RoBERTa KazNERD (Kazakh, Russian), spaCy (English; Russian if XLM-R is missing), names with initials; English forms by rules (a middle initial, "Last, First", a name after "Dear" / "Hi", Kazakh and Russian surnames in Latin letters) |
| `DATE_OF_BIRTH` | a date (ru/kk/en forms), a month and a year, or a year with a birth label ("Дата рождения", "г.р.", "туған күні", "DOB"), in a birth column or form row; the same date elsewhere; a date an IIN of the document encodes |
| `ADDRESS` | street level (ru/kk/en): a street with its house, a microdistrict or residential complex with a house or flat, a village plot, a PO box, Kazpost's building code; the whole chain with its postcode and city is one value. After an address label or under an address column also a street alone or "Абая 10", under a "Улица" column the street's name. A city or country alone is left |
| `ORGANIZATION` | a legal form with a name (ru/kk/en): `ТОО «…»`, `«…» ЖШС`, `АО …`, `ИП «…»`, the full forms, `… LLC` / `Ltd` / `GmbH`; the name alone elsewhere in the document. `ТОО`, `ЖШС` and `LLP` of one name share a placeholder. Organizations only a model finds are *suggestions*, kept unless approved in review |
| `KZ_ID_CARD` | number of a Kazakh ID card (удостоверение личности, жеке куәлік): 9 digits after an ID card label, or with a zero first anywhere in a document that names such a card |
| `KZ_PASSPORT` | Kazakh passport: `N` and 8 digits; not after the name of another document ("Договор N…") |
| `RU_PASSPORT` | Russian passport: series and number (`45 06 № 123456`), or a travel passport, after a passport or series label |
| `RU_INN` | Russian taxpayer number: 10 digits after an "ИНН" label, 12 digits with both check digits (unlabelled only if not a valid IIN or BIN) |
| `RU_SNILS` | Russian pension number: check number; `XXX-XXX-XXX YY` needs no label, 11 bare digits do |
| `RU_OGRN` | ОГРН (13 digits) and ОГРНИП (15): record kind, year, check digit |
| `RU_BANK_ACCOUNT` | Russian 20-digit account: its key agrees with a БИК in the text, or after an account label |
| `VEHICLE_PLATE` | plates of Kazakhstan (`123 ABC 02`) and Russia (`А123ВС 77`) by shape; an organization's (`123 AB 02`), older and other plates after a label ("госномер", "ГРНЗ") or next to a vehicle; Latin or Cyrillic letters |
| `VIN` | 17 characters: the check digit, a label or the usual shape; body and chassis numbers after a label |
| `VEHICLE_CERTIFICATE` | number of a registration certificate (техпаспорт, СРТС, СТС, ПТС) after its label |
| `QR_CODE` | a QR code on a PDF page, in a PNG or JPEG file or in a PNG or JPEG picture inside a DOCX or XLSX, whatever it says: painted over whole. One that is there and cannot be read is shown for review |
| `BIC` | БИК / SWIFT of Kazakh banks, Russian БИК after a label, a Russian bank's correspondent account. Off by default: it names a bank, not a person |

Every type is on by default except `BIC`. Choose types with `--entities`, e.g.
`--entities PERSON,KZ_IIN,PHONE_NUMBER,EMAIL_ADDRESS,BIC` (only these, BICs included). Dates without a birth label are left and counted in the report. An
organization without a legal form ("Kaspi Bank", "Министерство финансов") is at most a
model suggestion. Public organizations (banks, courts, counterparties) are replaced
like the rest: reject them in review to keep them. Details and limits:
`docs/architecture/categories.md`.

Languages: English, Russian, Kazakh, also mixed inside one document and inside one
sentence (a Russian name in an English line is read by the Russian model). Kazakh in the Latin
alphabet (the 2021 and the 2018 versions) is recognised as Kazakh and read through its
Cyrillic transliteration; the found values are shown and replaced in the original text.

## Use

```bash
privacy-engine analyze contract.txt                 # -> contract.txt.analysis (encrypted, 0600)
privacy-engine review contract.txt.analysis -i contract.txt   # approve / reject / edit
privacy-engine review contract.txt.analysis -i contract.txt --add "Проект Сокол" --type PROJECT
privacy-engine review contract.txt.analysis -i contract.txt --reject-text "React"
privacy-engine anonymize contract.txt -a contract.txt.analysis  # -> contract.anonymized.txt
privacy-engine process contract.txt                 # analyze + anonymize, no review
```

* Review: approving or rejecting a value decides every pending occurrence of it (same
  text and type, or the same normalized value: `12.08.1992` and `12 августа 1992`,
  `87011234567` and `+7 701 123 4567`); `a1` / `r1` decide one occurrence only. `--approve-text` and
  `--reject-text` decide a value without the interactive loop.
* Formats: plain text, CSV/TSV, DOCX, XLSX, PDF, and PNG and JPEG images. The format is
  detected from the file's content; `privacy-engine doctor` lists what is supported.
  Analysis files written before Phase 5 (unencrypted) are refused: run `analyze` again.
* Documents with content that cannot be inspected (embedded objects, macros, an Excel
  shared-workbook change history) are refused on export unless `--allow-unsupported` is
  given; that content is kept as is.
* PDF: text is really removed (redaction), not covered. Tables with lines between their
  columns are read cell by cell; others line by line. Scanned pages are read with OCR
  (Tesseract, English, Russian and Kazakh) when it is installed: values found in them are
  removed from the image pixels and the output is read again. Check pages read by OCR;
  pages OCR is unsure of refuse the export until you confirm (`--allow-unsupported`).
  Without OCR, scanned pages and text that cannot be read refuse the export. Check the
  pages named in a `pdf_layout_changed` warning. Text in hidden layers is treated as the
  rest.
* QR codes are read locally, in a separate process; their links are never opened. Very
  small or damaged ones can be missed: look through the pages (`docs/adr/0033-qr-codes.md`).
* Images (PNG and JPEG files; PNG and JPEG images in DOCX, XLSX and on PDF pages with
  text) are read with OCR when it is installed: values found in them are removed from
  the pixels (a placeholder is drawn there, or the area is filled black) and the output's
  images are read again. Every image is written without its metadata (EXIF with the
  location, XMP, comments). Images OCR is unsure of refuse the export until you confirm;
  icons are skipped, and images in other formats (EMF, WMF, SVG, GIF, TIFF) are reported
  as not inspected. A picture that Word keeps both as SVG and as PNG is read as PNG; with
  anything hidden in it, the SVG is removed. Check images yourself: OCR misreads and misses
  text.
* XLSX: a value found in a sheet name, defined name or table name refuses the export
  (formulas refer to those names): rename it in Excel, or reject that detection. So
  does a date in a pivot table's cache (it must stay a date: leave the column out of the
  pivot's source range and refresh, or delete the pivot table), and a cell whose formula
  holds the value (`=DATE(1998,3,13)`, `=35867`, `=TEXT(35867,"dd.mm.yyyy")`): Excel
  would calculate it again. A formula that refers to other cells is kept. Formulas saved
  without their value (files written by a program) are reported: open and save the file
  in Excel first.
* DOCX and XLSX: the file's own dates (created, saved, printed, revision and comment
  dates, a date picker's stored date, date-typed custom properties) and a chart's
  cached dates are checked too; one that holds a replaced date of birth is removed, as
  a placeholder is no date.
* Detections nobody reviewed are replaced by default (`--pending redact`);
  `--pending fail` refuses to anonymize until everything is reviewed. The exception is a
  model's organization suggestion: it is kept until approved, and does not block
  `--pending fail`; the report counts the suggestions kept.
* `--mode placeholder` (default): `[PERSON_001]`, the same value always gets the
  same placeholder. A person keeps one placeholder across the forms of their name
  ("Сапаров Ержан", "Сапарову Е.Б.", "Ержан Сапаровтың"); two people never share one,
  and a name that could be either of two people gets its own. `--mode blackout`:
  fixed-width `█████`.
* Before writing, the output is verified: no replaced value may remain, and a fresh
  scan must find no unreviewed identifiers. If verification fails, nothing is written
  (exit code 2).
* `anonymize` and `process` print a report: what was inspected, found and replaced, what
  could not be inspected, what the export changed besides the replacements, and
  verification. `--report report.json` also writes it; it holds counts and warnings
  only, no values or file names.
* The analysis file contains the original values. It is encrypted with the storage key
  (in the macOS Keychain), so it opens only for you on this computer; delete it when
  done. `privacy-engine doctor` names the key store.

### Putting the originals back into an AI's answer

```bash
privacy-engine process contract.txt --save-mapping          # prints the mapping's id
privacy-engine restore <id> answer.txt                      # originals back, to stdout
pbpaste | privacy-engine restore <id> -o restored.txt       # from stdin, into a 0600 file
privacy-engine mappings list                                # id, dates, document name
privacy-engine mappings delete <id>
privacy-engine mappings delete-all --yes                    # every mapping, and the key
```

* A mapping (which original each placeholder stands for) is kept only with
  `--save-mapping`, in placeholder mode, on `anonymize` or `process`. It is never
  written next to the output or into it.
* It is stored in the data folder (`mappings.sqlite3`), encrypted with AES-256-GCM
  under a key kept in the macOS Keychain; only an id and its dates are in the clear.
  It is kept 30 days (`--keep-days 1..365`), then deleted. `delete-all` deletes the key
  too, so even an old copy of the file cannot be opened; analysis files written before
  cannot be opened either.
* `restore` replaces the mapping's placeholders and leaves any other `[TYPE_NNN]` as it
  is, naming them. A value written in several forms in the document (declensions of a
  name) comes back in its first form: check the grammar. The restored text holds the
  originals: do not send it to an external service.

Automatic detection is never complete. Always check the output before sharing it.

## Local API

```bash
privacy-engine serve                      # http://127.0.0.1:8765/api/v1, never another address
privacy-engine serve --allow-dir ~/Documents --allow-origin http://localhost:1420
TOKEN=$(cat ~/Library/Application\ Support/privacy-engine/api-token)   # macOS
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8765/api/v1/health
```

Every request needs the token, which the server makes anew each time it starts (read
the file again after a restart). Only absolute paths inside the allowed folders are read
or written (default: your home folder, without hidden folders), and documents and
analyses stay in the server's memory. Before sending the token, a client can check that
the engine is the one listening: `GET /api/v1/handshake?nonce=<22–128 letters, digits, -
or _>` answers, without the token, with the HMAC-SHA256 of
`"privacy-engine handshake v1\n" + nonce` keyed with the token. The desktop application
always checks it. Mappings: `"save_mapping": true` (and `"mapping_days"`) on
`/redact` or `/process` saves one, and the job names it (`mapping_id`);
`GET /api/v1/mappings`, `POST /api/v1/mappings/{id}/restore` (`{"text": …}`),
`DELETE /api/v1/mappings/{id}` and `DELETE /api/v1/mappings` (all, and the key).
Clients that check the engine's proof before sending the token, with no dependencies:
`packages/python-sdk` (Python, standard library only) and `packages/typescript-sdk`
(TypeScript, for Node.js and the desktop window). See their READMEs.
Endpoints and security: `docs/architecture/phase-3.md`; threats:
`docs/adr/0021-threat-model.md`; mappings: `docs/adr/0022-reversible-mappings.md`.

## In a browser

```bash
cd apps/desktop && npm install && npm run build:web     # once, and after an update
uv run privacy-engine web                # --port: another port; --no-browser: only the link
```

The same window as the application's, at `http://127.0.0.1:8766`, with an engine of its own that
runs as long as the command does. On macOS that engine is in the same sandbox as the
application's. It can run beside the application.

* The link the command opens works once, within 5 minutes. Enter in the terminal makes a new one:
  for a second tab, or when the first was closed.
* A file you choose goes to that engine only, and stays in its memory. So does the result, until
  you press "Скачать"; then the browser saves it where it saves files. Only a verified result can
  be fetched, and a change in the review drops it.
* This engine reads and writes no files by path, so the page can reach only what you gave it.
* A reload of the page loses the list of documents. They stay in the engine's memory until the
  command stops.
* Models are installed with a command, not in the window.
* **Extensions of the browser can read the page.** No program can prevent that from outside.

Saved mappings are shared with the application. Why it is built so, and what it does not protect
from: [ADR 0043](docs/adr/0043-window-in-a-browser.md). Tried in Chrome, and in WebKit, the
engine of Safari.

## Desktop application

```bash
uv sync                                   # the engine the application starts
cd apps/desktop && npm install
npm run tauri dev                         # needs Rust (rustup) and Xcode on macOS
```

In development the application starts `privacy-engine serve` from the project's
`.venv`; a built application starts its own packaged engine (below). It stops the
engine on exit. On macOS it starts it in the kernel's sandbox (`sandbox-exec` with
`ENGINE_PROFILE` from `engine/sandbox.py`): the engine may only listen and answer on
loopback. The header's offline status says when the sandbox is on, and turns into a
warning if the engine's guard ever refused a network attempt. Drop documents on the window
(or choose them) to analyse them, then review the detections: confirm, reject, change
replacements, search the text (Cmd+F) and mark what was missed; then export a verified
copy and read its report. At export, a mapping can be saved (placeholders
only): the "Восстановление" screen then puts the originals back into an AI's answer.
Settings choose the categories, the replacement mode, what happens to unreviewed
detections, and how long mappings are kept, and delete every mapping. Files are read
and written only in the home folder, and no document is kept after the application
closes.
`npm test` runs the interface's unit tests; `npm run e2e` runs the end-to-end tests
(Playwright, in the installed Chrome, against a real engine of their own; the models
must be installed; `E2E_BROWSER_CHANNEL=msedge` takes Edge instead), and the window in a
browser with the real `privacy-engine web`. Status and
design: `docs/architecture/phase-3.md`.

### Building the application (macOS, Apple silicon)

```bash
uv run --no-sync python scripts/build_engine_bundle.py   # the packaged engine, offline
cd apps/desktop && npm run release                       # .app and .dmg in src-tauri/target/release/bundle
cd ../.. && scripts/verify_offline.sh --app "apps/desktop/src-tauri/target/release/bundle/macos/Privacy Engine.app"
```

The packaged engine is the project's Python with the locked packages, and needs neither
`uv` nor the project (`docs/adr/0027-packaging.md`). The models are not in the
installer: install a model pack in "Настройки → Модели". OCR also needs
`brew install tesseract`. The application is ad-hoc signed, not notarized: on another
Mac, open it once through System Settings → Privacy & Security → "Open Anyway".
Before giving a built application to others, see "Blocking distribution" in
`docs/release-checklist.md`.

## Development

```bash
uv run pytest                # tests run with networking disabled
uv run ruff check . && uv run mypy
uv run python scripts/benchmark.py             # detection quality on the text corpus
uv run python scripts/benchmark.py --generated dev        # on generated documents
uv run python scripts/benchmark.py --generated held-out   # scored only, errors not shown
uv run python scripts/benchmark_documents.py   # the whole pipeline on synthetic documents
uv run python scripts/fuzz_documents.py --cases 200   # mutated synthetic documents
```

Offline behaviour, checked by the operating system (macOS; `docs/adr/0024-offline-checked-by-the-os.md`):

```bash
scripts/verify_offline.sh --quick          # one document per format, one or two minutes
scripts/verify_offline.sh --report FILE    # every document; the report as Markdown
```

It runs the engine in the application's sandbox profile and checks that the kernel
refuses connections, datagrams and the name resolver, that the whole workflow (every
format, OCR, the CLI, the local API, the window in a browser) makes no network attempt,
and that `lsof` sees only loopback. Runtime packages with network code are listed, each with its reason, in
`docs/security/network-code.toml`; a test fails when one is added without review. To
give the CLI the same wall:

```bash
PROFILE=$(.venv/bin/python -I -c 'from engine.sandbox import ENGINE_PROFILE; print(ENGINE_PROFILE)')
sandbox-exec -p "$PROFILE" .venv/bin/privacy-engine process report.docx
```

Every document from outside is read first by a separate process with limits:
60 s and 2 GiB (`PRIVACY_ENGINE_PROBE_SECONDS`, `PRIVACY_ENGINE_PROBE_MEMORY_MB`).
Past them, the document is refused as possibly built to exhaust the computer.
Detection stops after 30 minutes (`PRIVACY_ENGINE_DETECTION_SECONDS`). See
`docs/adr/0023-hostile-documents.md`.

Design decisions are recorded in `docs/adr`; what each phase built is in
`docs/architecture`.

The benchmarks use synthetic data only (`tests/fixtures/corpus` and documents generated
by `engine/evaluation/generator.py`); their scores describe that data, not real
documents. Public datasets (KazNERD, FactRuEval-2016) are evaluated by
`scripts/eval_kazakh_ner.py` and `scripts/eval_russian_ner.py` and are not stored here.

## Contributing, security, licence

* How to report a bug or change something: [CONTRIBUTING.md](CONTRIBUTING.md). **Never put
  real documents or data in an issue.**
* A value left in an exported file, or anything that leaves the computer:
  [SECURITY.md](SECURITY.md), privately.
* Copyright (C) 2026 Adil Nurlan. The program is free software under the
  [GNU Affero General Public License, version 3](LICENSE): anyone may use, change and share it;
  who shares a changed version, or offers one over a network, shares its source too. It comes
  without any warranty. Why this licence: [ADR 0036](docs/adr/0036-licence.md).
* Software and models of others, with their licences and authors:
  [THIRD_PARTY.md](THIRD_PARTY.md).
