# Security and quality report: MVP 0.1.0

Date: 2026-12-24 (Phase 5, step 8).

Measured on an Apple silicon Mac running macOS 26.5.

**What was checked.** The engine was checked twice: from the project's environment, and
packaged inside the built application (`Privacy Engine.app`, ADR 0027). The models were:

- `en_core_web_md` 3.8.0;
- XLM-R KazNERD int8, for Russian and Kazakh;
- Tesseract 5 with `tessdata_best`.

Every document and value used here is invented, except the public FactRuEval-2016 news
texts, which were only scored.

**What the results mean.** They describe these runs on these inputs. They are evidence,
not a proof: they do not show that no input could make the engine leak a value or try
the network, or that every sensitive value in a real document is found. Detection is
never complete. The application asks for review, and its reports never call a document
fully anonymized.

## The security requirements of `CLAUDE.md`

| # | Requirement | How it is met | Evidence | Status |
| --- | --- | --- | --- | --- |
| 1 | No cloud inference | every model runs in the engine's process: spaCy, ONNX Runtime, Tesseract as a local program | ADR 0002; the offline check's workflow | met |
| 2 | No external document uploads | documents are read and written by path, on this computer; the engine listens on 127.0.0.1 only | ADR 0011, 0024; `tests/security/test_api_security.py` | met |
| 3 | No telemetry with document information | no telemetry at all: FastAPI's is off, none in the window | ADR 0013; the offline check: no outbound event | met |
| 4 | No external network requests during processing | the in-process guard, and the kernel's sandbox on macOS (the application always uses it) | the offline check on the packaged engine (below) | met on macOS; other systems have the guard only |
| 5 | No sensitive information in logs | library messages and exception text are withheld; reports carry counts, never values | ADR 0010, 0021 finding 2; `test_safe_logging.py`; the fuzzer checks the log of every case | met |
| 6 | Encrypted local mapping storage | AES-GCM per record, the key in the macOS Keychain; analysis files sealed the same way | ADR 0022; `tests/storage` | met |
| 7 | Secure temporary file handling | outputs written atomically next to their target; the probe and Tesseract use pipes, not files | ADR 0023; `test_hostile_documents.py` | met |
| 8 | Metadata inspection and removal | DOCX, XLSX and PDF metadata inspected; identity metadata removed | ADR 0009; the document benchmark (`authors`, `metadata`) | met |
| 9 | Export verification | every output is read again before it is written; a failed check writes nothing | ADR 0004; the document benchmark: 16 of 16 verified | met |
| 10 | No silent cloud fallback | there is no cloud path. A missing model stops analysis (`model_missing`) unless degraded results are asked for, and then it is reported | ADR 0002, 0027 | met |
| 11 | All model inference local | as 1; models are checked against their hashes before use | ADR 0002, 0027 | met |
| 12 | Processing without internet access | the offline check runs with the network closed by the kernel | the reports in `reports/` | met |

## Threat model (ADR 0021), tested

| Adversary | Defence | Tests | Result |
| --- | --- | --- | --- |
| The network | loopback only; nothing sent out | `test_api_security.py` (117), `test_offline.py`, `test_offline_os.py`, the offline check | pass |
| A web page in a browser | Host and Origin checks, a bearer token, CORS only for the application | `test_api_security.py` | pass |
| Another user of the computer | private folders and files, the engine's proof before the token, a new token at each start | `test_api_security.py`, the SDK tests, Rust `a_program_without_the_token_is_not_the_engine` | pass |
| A hostile document | a probe in a child process with limits; checks before decoding; no DTDs; OCR in its own sandbox | `test_hostile_documents.py` (19), `test_probe.py` (15), `test_fuzz.py` (16), the fuzzer | pass |
| A hostile model pack | only this release's files, by their hashes; links, paths, sizes and headers refused before anything is written | `test_model_pack.py` (33) | pass |
| A library the engine uses | the guard, the kernel's sandbox, logs without library messages | the offline check, `test_network_audit.py`, `test_safe_logging.py` | pass |
| The AI service the output goes to | approved values removed and verified; review required | the document benchmark; export verification | pass: 100 % of approved values removed |

Out of scope, as in ADR 0021: programs running as the same user, an administrator,
someone at an unlocked computer, malware, and a dependency compromised before it was
pinned.

## The audit of steps 5 to 7

ADR 0021 audited Phases 1 to 4. Steps 5 to 7 added the SDKs, the model pack and its
installer in the window, and the packaged engine. Two findings, both low, were fixed in
this step:

9. **A model pack could make the installer read a large header into memory** (low).
   - The cause: `tarfile` reads a pax or GNU long-name header whole. A pack with a
     300 MB header took 318 MB.
   - What limits it: the installer is a separate process, and the memory is no more
     than the file's size.
   - A path to a FIFO would have made the installer wait for ever.
   - Fix: before `tarfile` reads it, the pack must be a regular file. Its headers are
     walked, an extended header larger than 64 KiB is refused, and so are more entries
     than the release has.
10. **The installer could create the data folder with ordinary permissions** (low).
    When `models install` ran before anything else, the data folder was made 0755, not
    0700. Others could list it; no file in it was readable. It is now made private
    first.

Checked and kept:

* **The installer in the window.** `install_models` takes a path from the window. The
  worst a compromised window can do with it is install this release's models.
* **No path from the pack is used.** Every name is checked against the release's list
  before anything is written.
* **The packaged engine** starts with `-I -B`. The user's `PYTHON*` variables, user site
  and current folder are ignored, and nothing is written into the signed application:
  its seal holds after a run.
* **It cannot install anything.** pip and ensurepip are gone, and so are all launchers
  but `python3`.
* **No path of the build computer** is in the bundle: the build searches every file
  for them.
* **The SDKs** send the token only after the engine's proof. They use no proxy, follow
  no redirect and look up no name (ADR 0025, 0026).
* **`/health`'s new `models` field** carries states only, no paths or values.

Accepted:

* **The models in the store** are checked against their own manifests, not against the
  release's list. The store is in the private data folder; only the same user can write
  there, which is out of scope. The list is enforced when a pack is installed.
* **The ad-hoc signature** shows tampering when checked (`codesign --verify`), but
  macOS does not check it at each start. Without a Developer ID and notarization,
  whoever can write into the application can change it. That is the same user or an
  administrator, both out of scope.
* **Other systems.** The sandbox is macOS's. Elsewhere the in-process guard is the only
  wall; the release is macOS only.

## The runs of this report

| Run | Result |
| --- | --- |
| Offline check, the project's environment ([report](reports/2026-12-24-offline-project-environment.md)) | PASSED |
| Offline check, the packaged engine of the built application ([report](reports/2026-12-24-offline-packaged-application.md)) | PASSED; the bundle unchanged after the run |
| The SDKs (Python and TypeScript) against the packaged engine | 60 of 60 |
| The bundle and the application (`test_engine_bundle.py`) | 9 of 9: the record matches, no pip, no path of the build computer, the seal holds |
| `codesign --verify --deep --strict` after the runs | valid |
| The model pack installed into an empty store by the packaged engine, then `doctor` | ok |
| The fuzzer: 60 mutations of each of 18 seeds (DOCX, XLSX, PDF, CSV in four language groups; PNG, JPEG) | 1 080 cases, 0 failed; slowest 4.8 s |
| The fuzzer: an earlier, longer run stopped after its first two seeds | 2 000 cases (DOCX, XLSX), 0 failed |
| The whole test suite | 2044 passed; the window's 28 unit and 26 end-to-end tests; Rust 13 |

Each offline check covers:

- the sandbox's walls (TCP over IPv4 and IPv6, UDP, the name resolver by both routes,
  loopback connect, a child process);
- 20 documents in every format, including OCR of images and a scanned PDF, with the
  in-process guard off and an audit hook recording every network event;
- the CLI and 22 jobs of the local API;
- `lsof` samples of the engine and its children;
- the reviewed list of packages with network code.

In both runs:

- no outbound event was recorded and the guard refused nothing;
- `lsof` saw only loopback, in about 400 samples of 80 processes or more;
- 30 of the 85 runtime packages have network code, all of it reviewed;
- the 7 marked as never imported were not loaded.

A fuzz case passes when the document is read or refused with a document error, no
value of the seed appears in the log or an error, and it ends within 20 seconds.

## Quality against the targets of `CLAUDE.md`

Generated documents: 25 per language and kind, from this project's own templates. The
held-out split is only scored; its errors are not looked at. Exact span match unless
said otherwise. The figures are the same as at the end of Phase 4: no detection rule
changed in Phase 5.

| Target | Source | Result | Met |
| --- | --- | --- | --- |
| 99 %+ precision and recall, deterministic identifiers | hand-written corpus (233 values) | 100 % / 100 % | yes |
| | generated, held-out: IIN, BIN, IBAN, card, e-mail, IP, date of birth, ID card and passport numbers, Russian identifiers | 100 % / 100 % for each type | yes |
| | generated, held-out: phones (875) | 97.1 % / 97.1 % exact; 100 % overlap and characters removed | no, on exact spans: each number is removed whole, with other boundaries |
| 95 %+ NER recall | generated, held-out PERSON: ru, kk, mixed | 100 %, 100 %, 99.8 % | yes |
| | generated, held-out PERSON: en | 96.6 % (P 98.8 %) | yes |
| | generated, held-out ORGANIZATION | 100 % (P 99.8 %) | yes |
| | FactRuEval-2016 test, PERSON (132 news documents) | 92.0 % exact, 96.5 % overlap, P 94.2 % | no, on exact spans |
| | generated scans, held-out: values found after OCR | 86.0 % clean, 82.7 % poor scans; 89.2 % on the pages' true text | no |
| 100 % removal of approved detections from exported files | document benchmark (16 documents: CSV, DOCX, PDF, XLSX) | 100 %; 16 of 16 verified | yes |
| | the same, all gold values | 99.8 % (956); PDF 99.1 %: 2 of 21 outline values | no |

Other figures:

* **All types, held-out:**
  - P 99.5 %, R 99.4 %, F1 99.5 %;
  - 99.9 % of gold characters removed;
  - 7 234 values.
* **Placeholders:** 2.2 % of people get more than one placeholder; none is shared by two
  people.
* **Formatting kept** outside the replacements: 100 % of text and structure in all four
  formats (document benchmark).
* **OCR, character error rate.** Clean pages: 0.9 % English, 2.7 % Kazakh, 3.2 %
  Russian. Kazakh in Latin letters: 16.5 %; the installed models lack its letters. 12 %
  of the held-out pages need the user's confirmation.

## Time and memory

The packaged engine of the built application, serving in its sandbox, processes each
synthetic document once through the SDK: analysis, export and verification, with
placeholders.

- Answering after start: 2.4 s. The first document, which loads the models: 2.6 s.
- Peak memory of the engine process: 1.9 GB, the probe's worker included. The XLM-R
  model takes most of it.

| Format | Documents | Median | Slowest |
| --- | --- | --- | --- |
| Text | 1 | 0.3 s | 0.3 s |
| CSV | 4 | 1.1 s | 3.2 s |
| XLSX | 4 | 1.8 s | 4.2 s |
| PDF (one of them scanned, read with OCR) | 5 | 1.6 s | 5.2 s |
| DOCX | 4 | 4.8 s | 7.4 s |
| PNG, JPEG (OCR) | 2 | 0.5 s | 0.5 s |

From the benchmarks:

- analysis takes 121 ms per generated sample and 591 ms per FactRuEval news document;
- OCR takes 1.3 s per clean page and 1.9 s per poor scan.

## What is not covered

* **Real documents.** Every figure above comes from synthetic documents or public news.
* **Other platforms.** The release is for macOS, and so is every figure above. This report
  first said that the engine runs on Windows; it did not start there. It does since
  2026-12-30 ([ADR 0042](../adr/0042-engine-on-windows.md)), without the application, a
  kernel sandbox or a benchmark of its own. Linux was not tried.
* **Not yet supported:**
  - PPTX and ODT;
  - custom recognizers in the interface.
* **Content the engine cannot inspect** refuses the export unless it is allowed, and is
  then kept as it is:
  - embedded objects, macros, an Excel shared-workbook history;
  - images in EMF, WMF, SVG, GIF or TIFF.
* **Automated tests do not cover:**
  - the clicks of the built application's window (they run in a browser against a real
    engine);
  - the model-pack dialog. Rust and Python cover it below the window.
