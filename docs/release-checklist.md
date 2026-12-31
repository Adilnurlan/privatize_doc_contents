# Release checklist

How a release is built and checked, and the state of 0.1.0, the MVP (2026-12-24). Each
item names its command; for 0.1.0, the result of that run.

## Before building

| Item | Command | 0.1.0 |
| --- | --- | --- |
| Tests | `uv run --no-sync pytest` | 2044 passed |
| Lint and types | `uv run --no-sync ruff check . && uv run --no-sync ruff format --check engine tests scripts packages && uv run --no-sync mypy` | clean |
| Window | `cd apps/desktop && npm run typecheck && npm test && npm run e2e` | types clean; 28 unit tests; 26 of 26 end-to-end |
| TypeScript SDK | `cd packages/typescript-sdk && npx tsc --noEmit && npm test && npm run build` | 17 passed, 5 against a real engine run from pytest |
| Rust | `cd apps/desktop/src-tauri && cargo fmt --check && cargo clippy --offline --all-targets && cargo test --offline` | 13 passed (1 needs a running engine); clippy clean |
| Models pinned | `uv run --no-sync python scripts/pin_models.py` after a model changed; `engine/models/release_models.json` committed | unchanged since step 7 |
| Detection quality | `scripts/benchmark.py`, `--generated held-out`, `benchmark_documents.py`, `benchmark_ocr.py --split held-out`, `eval_russian_ner.py` | `docs/security/mvp-security-report.md` |
| Licences of others | `uv run --no-sync python scripts/list_third_party.py --check` | not yet |
| Hostile documents | `uv run --no-sync python scripts/fuzz_documents.py --cases 60` | 1 080 cases over 18 seeds, 0 failed |

## Building

| Item | Command | 0.1.0 |
| --- | --- | --- |
| The packaged engine | `uv run --no-sync python scripts/build_engine_bundle.py` | 604 MB, 13 904 files, 85 packages; `doctor` ok with an empty environment |
| The application | `cd apps/desktop && npm run release` | `.app` 585 MiB, `.dmg` 214 MiB; ad-hoc signed |
| The model pack | `uv run --no-sync privacy-engine models pack privacy-engine-models-0.1.0.tar` | 616 MB; SHA-256 below |

## On what was built

| Item | Command | 0.1.0 |
| --- | --- | --- |
| Offline, the packaged engine | `scripts/verify_offline.sh --app "apps/desktop/src-tauri/target/release/bundle/macos/Privacy Engine.app" --report …` | PASSED (`docs/security/reports/2026-12-24-offline-packaged-application.md`) |
| SDKs against the packaged engine | `PRIVACY_ENGINE_TEST_PYTHON=".../Contents/Resources/engine/bin/python3" uv run --no-sync pytest tests/sdk` | 60 of 60 |
| The bundle and the application | `uv run --no-sync pytest tests/security/test_engine_bundle.py` (the record, no pip, no paths of the build computer, the seal) | 9 of 9 |
| Signature | `codesign --verify --deep --strict "….app"` | valid (ad-hoc) |
| The pack installs | `privacy-engine models install` into an empty store with the packaged engine, then `doctor` | installed; `doctor` ok; a pack with one changed byte refused |
| The application starts | the built `.app`: the engine from `Resources`, `/health` `sandboxed: true`, the window connected, the engine stops with it | done by hand at step 7 |

## Blocking distribution

Building is not blocked by these. Giving the application to anyone else is.

- [x] **The PyMuPDF licence.** The project is under the AGPL-3.0 since 2026-12-28
  ([ADR 0036](adr/0036-licence.md)). An application given to others comes with a link to its
  source at that version.
- [ ] **Licence texts in the application.** The packaged engine holds those of its Python
  packages. Those of the npm packages in the window and of the Rust crates are not in the
  `.app` yet (`THIRD_PARTY.md` names them).
- [ ] **Notarization.** It needs an Apple Developer account and a Developer ID
  signature. Until then, Gatekeeper refuses the first start on another Mac: System
  Settings → Privacy & Security → "Open Anyway", once.

## Known limitations of 0.1.0

* **Platform.** macOS 11 or later on Apple silicon only.
* **Models.** The model pack is a separate file, handed over by disk or shared folder;
  there is no download. Without it, analysis is refused (`model_missing`).
* **OCR** needs Tesseract from Homebrew (`brew install tesseract`). Without it, scanned
  pages and image files refuse the export.
* **Not yet supported:**
  - PPTX and ODT;
  - custom recognizers in the interface;
  - an auto-updater: a new version is a new `.dmg`.
* **Content that cannot be inspected** refuses the export unless allowed: embedded
  objects, macros, images in EMF, WMF, SVG, GIF or TIFF.
* **Detection is never complete.** Every export is verified, and review is required
  before anything is shared. Quality against the targets is in
  `docs/security/mvp-security-report.md`: deterministic identifiers meet them, names in
  news and text read by OCR do not.

## Artifacts of 0.1.0

Not in git, and not published: see "Blocking distribution".

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.1.0_aarch64.dmg` | 223 954 288 bytes | `421f4cc76d12c36d09d912ea16222d70fc5e27c0d1aa4f0d19225bdf9f5cac4e` |
| `privacy-engine-models-0.1.0.tar` (the model pack) | 616 038 400 bytes | `6d78b9a052705aba307f5a1e414ae29bfd96b539d0eb9d04e670ead0d1713a53` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 904 files | `182bd57b19fd26ef52d77ebe2b9b12e2d6eaf4ad0050f3a8c429f950515aad79` |

The 0.1.0 `.dmg` was not kept: the bundler empties `bundle/dmg` before every build, so copy
an installer elsewhere before building the next one. The tag `v0.1.0` builds it again, with
another hash.

## 0.1.1 (2026-12-26)

The desktop application only: a button for the light and the dark theme, light by default.
The engine, its version (0.1.0), the SDKs and the model pack are those of 0.1.0.

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.1.1_aarch64.dmg` | 223 955 161 bytes | `5905844689d0f95b62f53b98a10f8a09279f308ec9e2787e9c68fd2184f9eaf5` |

Run for it: the window's types, 28 unit and 28 end-to-end tests; Rust, 13 passed, clippy
clean; the bundle, 9 of 9; the SDKs against the packaged engine, 60 of 60; the offline
check of the packaged application, passed; the signature; the application starts. Not run
again, since the engine did not change: the full pytest suite, the benchmarks, the hostile
documents.

## 0.2.0 (2026-12-26)

The review screen is new: a person decides on values instead of detections and reads the
document before and after (`docs/architecture/phase-3.md`, step 4). The engine is 0.1.1: a
value marked by hand is also found where a line breaks inside it. The SDKs and the model
pack are those of 0.1.0.

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.2.0_aarch64.dmg` | 223 961 366 bytes | `a7297aab5f7358f96df069bf8fecd7a477be22ba76128814d40036982ce78187` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 904 files | `098c1aca18338c50527508e7654985f1146c0c399baa8449143857b9e59d7b86` |

Run for it: pytest, 2045 passed; lint and types clean; the window's types, 39 unit and 34
end-to-end tests; Rust, 13 passed, clippy clean; the bundle, 9 of 9; the SDKs against the
packaged engine, 60 of 60; the offline check of the packaged application, passed; the
signature. Not run again, since detection did not change: the benchmarks and the hostile
documents. The built application was started: `/health` answers, offline and sandboxed.

## 0.2.1 (2026-12-27)

The category "Другое" (`OTHER`): any text hidden by hand in the review
(`docs/architecture/phase-3.md`, step 4). The engine is 0.1.2: it takes a text of up to
5000 characters and keeps the detections inside it. The SDKs (only a comment changed) and
the model pack are those of 0.1.0.

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.2.1_aarch64.dmg` | 223 951 288 bytes | `5d5a52be42095c64dcbac6f85e0ec273bc06e96845c1f32fefb5724a7d67596c` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 904 files | `3ed21a7aae03bdb1fc95c66899df8c59aa9163986c4692128bfb28c8ad11cf24` |

Run for it: pytest, 2058 passed; lint and types clean; the window's types, 41 unit and 37
end-to-end tests; Rust, 13 passed, clippy clean; the bundle, 9 of 9; the SDKs against the
packaged engine, 60 of 60; the offline check of the packaged application, passed; the
signature. Not run again, since detection did not change: the benchmarks and the hostile
documents. The built application was started: `/health` answers, offline and sandboxed.

## 0.3.0 (2026-12-27)

The review shows the real pages of a PDF or an image file, and areas of them can be painted
over: signatures, stamps, photos, handwriting (ADR 0028). The engine is 0.1.3: it removes
everything under an area, checks the output for it, and draws page pictures in a child
process. The SDKs have the new calls (`layout`, `page`, `areas`); the model pack is that of
0.1.0.

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.3.0_aarch64.dmg` | 224 038 811 bytes | `e3b8c3b42b181821f9287d25713e0833345accf3d920be633f0fe95b168b3f0b` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 912 files | `d6468d8cc63f36cae9c15b07b9fe5bf44afdc8a03b42256acd420aaf39467d22` |

Run for it: pytest, 2112 passed (the hostile documents among them); lint and types clean;
the window's types, 47 unit and 41 end-to-end tests; Rust, 13 passed, clippy clean; the
bundle, 9 of 9; the SDKs against the packaged engine, 69 of 69; the offline check of the
packaged application, passed; the signature. Not run again, since detection did not change:
the benchmarks. The built application was started by hand on 2026-12-27: `/health` ok, engine
0.1.3, offline and sandboxed. Its window was tried only in a browser, not in the application.

## 0.4.0 (2026-12-27)

The review shows a page as it will be in the file, beside the page as it is (ADR 0029),
and pages are turned by "‹ ›" and the keys ← →. The engine is 0.1.4: it draws that page with
the export's own code, and no longer reads scans of more than 64 pages again at export. In
the SDKs `page` and `page_picture` take `after`; the model pack is that of 0.1.0.

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.4.0_aarch64.dmg` | 224 041 866 bytes | `723c2c4a0d9bd3f3524ced5aedd026d66bf3924a55a610936f473a4ed84074df` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 914 files | `d798152493b36fcf3020964f4fa05d7c3a9a3240ebd46ef8f57ec623837f1f3c` |

Run for it: pytest, 2124 passed (the hostile documents among them); lint and types clean;
the window's types, 47 unit and 43 end-to-end tests; Rust, 13 passed, clippy clean; the
bundle, 9 of 9; the SDKs against the packaged engine, 69 of 69; the offline check of the
packaged application, passed; the signature. The offline check failed once by its own
mistake, now corrected: as a run ended it could ask for the sockets of no process, and got
those of every program on the computer. Not run again, since detection did not change: the
benchmarks. The built application was started by hand on 2026-12-27: `/health` ok, engine
0.1.4, offline. Its window was tried only in a browser, not in the application.

## 0.5.0 (2026-12-27)

The menu is in the header, and every page is shown small beside the pages: what was found,
what was painted over, which pages were on screen. Only the window changed: the engine is
the 0.1.4 of 0.4.0, the model pack that of 0.1.0.

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.5.0_aarch64.dmg` | 224 041 337 bytes | `daa850d9572ed262130110af5f1869b18ab8af0573b96369e946bd4905297930` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 914 files | `d798152493b36fcf3020964f4fa05d7c3a9a3240ebd46ef8f57ec623837f1f3c` |

Run for it: pytest, 2124 passed; lint and types clean; the window's types, 47 unit and 44
end-to-end tests; Rust, 13 passed, clippy clean; the bundle, 9 of 9; the SDKs against the
packaged engine, 69 of 69; the offline check of the packaged application, passed; the
signature. Not run again, since detection did not change: the benchmarks. The built
application was started by hand on 2026-12-27: `/health` ok, engine 0.1.4, offline and
sandboxed. Its window was tried only in a browser, not in the application.

## 0.6.0 (2026-12-27)

Tables of DOCX, XLSX and CSV stand as tables in the review, before and after level with each
other, and large documents are shown whole (ADR 0030). The engine is 0.1.5: it says how many
rows and columns a merged cell takes (`row_span`, `column_span`, also in the SDKs), and opens
DOCX files with a table cell inside a content control, which it could not read before. The
model pack is that of 0.1.0.

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.6.0_aarch64.dmg` | 224 035 360 bytes | `5019a6f717d5ca7e8810ab5cf179cf9e4ee52ca1e0adb631e6238d6622c9cce2` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 914 files | `0106bec0e2eef6ebc3e187f0bff58516049e7145b3670d305a6fef52271b8743` |

Run for it: pytest, 2128 passed; lint and types clean; the window's types, 58 unit and 48
end-to-end tests; Rust, 13 passed, clippy clean; the bundle, 9 of 9; the SDKs against the
packaged engine, 69 of 69; the offline check of the packaged application, passed; the
signature. Not run again, since detection did not change: the benchmarks. The built
application was started by hand on 2026-12-27: `/health` ok, engine 0.1.5, offline and
sandboxed. Its window was tried only in a browser, not in the application.

## 0.7.0 (2026-12-27)

A Word file is turned page by page in the review, with small pages beside it, about where
Word broke it when it last saved the file (ADR 0031). Going to a place far away now ends
exactly there. The engine is 0.1.6: blocks of a DOCX say about which page they are on
(`about_page`, also in the SDKs). The model pack is that of 0.1.0.

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.7.0_aarch64.dmg` | 224 056 400 bytes | `f5e7b76577e69ba3551b7237b5ce56b8e004d6051ac89538e9c7294f0ed8861b` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 916 files | `41f25782bccd4302958dff6adeee997d32e190a0470bfe606d32bc8bbea4d7c3` |

Run for it: pytest, 2133 passed; lint and types clean; the window's types, 63 unit and 51
end-to-end tests; Rust, 13 passed, clippy clean; the bundle, 9 of 9; the SDKs against the
packaged engine, 69 of 69; the offline check of the packaged application, passed; the
signature. Not run again, since detection did not change: the benchmarks. Not tried: a file
saved by Word itself, only synthetic ones with its marks. Not done yet: starting the built
application by hand.

## 0.8.0 (2026-12-27)

A Word file is shown with its headings, list numbers, bold text, alignment and pictures, the
cells of a workbook with their bold text and alignment (ADR 0032). A picture "После" is the
one the export writes. The engine is 0.1.7, with two new requests, `formatting` and
`pictures/{n}`, also in the SDKs. The model pack is that of 0.1.0.

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.8.0_aarch64.dmg` | 224 095 947 bytes | `659a963a96832e2ac486b845fd24f94de2965da7309dad58e24acd8b5043e608` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 922 files | `e84d2a7ff3ab23e774b7339c4e5f5bcd8556407e7d8b543f8d1310c8a2577759` |

Run for it: pytest, 2160 passed; lint and types clean; the window's types, 66 unit and 54
end-to-end tests; Rust, 13 passed, clippy clean; the bundle, 9 of 9; the SDKs against the
packaged engine, 78 of 78; the offline check of the packaged application, passed; the
signature; 3377 damaged DOCX and XLSX files read for their look, none failed. A picture with
a number in it was tried once in the window with OCR on (its tests run without). Not run
again, since detection did not change: the benchmarks. Not tried: a file saved by Word
itself. The built application was started by hand on 2026-12-27: `/health` ok, engine
0.1.7, offline and sandboxed. Its window was tried only in a browser, not in the
application.

## 0.9.0 (2026-12-28)

QR codes on PDF pages and in PNG and JPEG files are found, shown in the review and painted
over whole (ADR 0033). **Text in hidden layers of a PDF is now read, removed and checked:
every version before left it in the file, and its warning said otherwise.** A PDF exported
before with the warning about layers (`pdf_layers`) should be exported again. The engine is
0.1.8, with one new package, `zxing-cpp` 3.2.2 (Apache-2.0). The model pack is that of
0.1.0.

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.9.0_aarch64.dmg` | 225 002 874 bytes | `d425da23f73325756f8036cfc21bb73e8b4f84ea2154d0323324949eaa05bb24` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 937 files | `8fda06d6c0fec08c4301818dbd137157c21320d36eaa3dbb6a7bbfc64631a862` |

Run for it: pytest, 2226 passed; lint and types clean; the window's types, 68 unit and 55
end-to-end tests; Rust, 13 passed, clippy clean; the bundle, 9 of 9; the SDKs against the
packaged engine, 78 of 78; the offline check of the packaged application (quick), passed;
the signature; the packaged engine reads codes inside the application's sandbox; 120
damaged files with codes, none failed. The built application was started by hand on
2026-12-28: `/health` ok, engine 0.1.8, offline and sandboxed. Its window was tried only in
a browser, not in the application. Not run again: the benchmarks (no recognizer or model
changed). Not tried: a photo or a scan of a printed code, only drawn ones.

## 0.10.0 (2026-12-28)

QR codes in the PNG and JPEG pictures inside a DOCX or XLSX are found, shown and painted over
in the picture itself (ADR 0033). **A picture that Word keeps both as SVG and as PNG had only
its PNG changed, while Word shows the SVG: what was hidden in it could still be seen.** Now
the SVG is removed then. A DOCX or XLSX with such pictures, exported before, should be
exported again. The engine is 0.1.9; no new packages. The model pack is that of 0.1.0.

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.10.0_aarch64.dmg` | 225 029 877 bytes | `61c530523ec880b88d4bbb016cb8d68758bfddeade99f225e590b274b52a6dc2` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 937 files | `766f65439d9ec2f7d015daa2b52a6569cc961123c646bc31bc1fd2aa413950da` |

Run for it: pytest, 2264 passed; lint and types clean; the window's types, 69 unit and 56
end-to-end tests; Rust, 13 passed, clippy clean; the bundle, 9 of 9; the SDKs against the
packaged engine, 78 of 78; the offline check of the packaged application (quick), passed;
the signature; the packaged engine paints over codes in a PDF, a PNG, a DOCX and an XLSX,
also inside the application's sandbox; 240 damaged DOCX and XLSX files with codes, none
failed. The built application was started by hand on 2026-12-28: `/health` ok, engine 0.1.9,
offline and sandboxed. Its window was tried only in a browser, not in the application. Not
run again: the benchmarks (no recognizer or model changed). Not tried: a file saved by Word
or Excel itself, with an SVG or without, and a photo of a printed code.

## 0.10.1 (2026-12-28)

The six bugs of the first manual test (`docs/manual-testing/bugs.md`). **The export check
said "passed" while a hidden phone number was still in the file, when it was broken over two
lines with another number under it; the same held for an e-mail address or a company's name
broken over a line.** A PDF with a narrow table, exported before, should be exported again.
Tables of a PDF are read cell by cell (ADR 0034), column titles like "ИИН" stay, a first
name alone gets its person's placeholder in every case, a password is named as the reason of
a refusal, and 70 pages take 24 s instead of 35 s (ADR 0035). The engine is 0.1.10; no new
packages. The SDKs know the code `password_protected`. The model pack is that of 0.1.0.

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.10.1_aarch64.dmg` | 225 041 726 bytes | `18ccb127f34f38d590a94bd0c3430e8f62aec9350f7c1bfd40ad6d2302224123` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 939 files | `808772d6d3f89cf5530393e04d6f040a517b225ec7924fbaf7bf70db25035383` |

Run for it: pytest, 2329 passed; lint and types clean; the window's types, 69 unit and 57
end-to-end tests; Rust, 13 passed, clippy clean; the bundle, 9 of 9; the SDKs against the
packaged engine, 78 of 78; the offline check of the packaged application (quick), passed;
the signature; damaged PDF and DOCX files, none failed. The benchmarks against 0.10.0: the
corpus, the held-out split and OCR the same; the documents the same, without the 6 false
replacements of the title "ИИН". The packaged engine replaced everything it should in the
files of the manual test. The built application was started on 2026-12-28: `/health` ok,
engine 0.1.10, offline and sandboxed. Its window was tried only in a browser, not in the
application. Not run again: FactRuEval, whose texts are no longer on this computer. One
end-to-end test failed once under load: it scrolled by script while the window still held
its place; corrected in the test, then 30 of 30 under load.

## 0.10.2 (2026-12-29)

BUG-007 of the manual test: the export of a PDF was refused with "replaced values are still in
the output", and nothing could be done about it. **With 1.5 line spacing every line of a PDF
was read as a paragraph of its own, and a value that goes on on the next line was not found
there: 0.10.1 refuses such an export, 0.10.0 and before wrote the file with the value in it
and said nothing.** A PDF with wide line spacing, exported before 0.10.1, should be exported
again. The lines of a paragraph are one block now, and a value may run over two paragraphs,
cells or pages (ADR 0037). The engine is 0.1.11; no new packages. The SDKs have the new field
`whole_text`. The model pack is that of 0.1.0.

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.10.2_aarch64.dmg` | 225 070 979 bytes | `8fa5a0cc14482f1dda2eaab47f7a5691d3f18b0da3351c0c5c46fe6e8bad875c` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 942 files | `bd5b2efd0925c542d5064fdfbbd27fc1f40477747dca0bf2fc71f5fd87e9734a` |

Run for it: pytest, 2367 passed; lint and types clean; the licences of others; the window's
types, 69 unit and 57 end-to-end tests; Rust, 13 passed, clippy clean; the bundle, 9 of 9; the
SDKs against the packaged engine, 78 of 78; the offline check of the packaged application
(quick), passed; the signature; damaged PDF files, none failed. The benchmarks (the corpus,
the held-out split, OCR, the documents) are those of 0.10.1. Random invented PDFs of many
layouts: 0.10.1 refused 86 of 96 exports, this version none of 137, and no value was left. The
packaged engine replaced a name on two lines everywhere in an invented PDF. The built
application was started on 2026-12-29: `/health` ok, engine 0.1.11, offline and sandboxed. Its
window was tried only in a browser, not in the application. Not tried: the real document of
BUG-007, which stays with its owner. Not run again: FactRuEval, whose texts are not on this
computer.

## 0.10.3 (2026-12-29)

A search in the review (Cmd+F or the field over the list, ADR 0039), and three new
categories: plates, VINs with body and chassis numbers, and registration certificates of
vehicles (ADR 0038). They are on by default. **A name cut by a hyphen at the end of a line
was not found again there: up to 0.10.2 its second piece stayed in the exported file, and
the check said nothing.** A document with words cut that way, exported before, should be
exported again (ADR 0037, addition). The engine is 0.1.12; no new packages. The API and the
SDKs have a new call, `POST /documents/{id}/places`. The model pack is that of 0.1.0.

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.10.3_aarch64.dmg` | 225 129 977 bytes | `b41ffb9dd6aa10843fc24b6f66297eb7a030f1216ddd22f37657eb85478530e3` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 944 files | `e16285c9716d7b751ad80fe908a1cf6a1437c743558c800e761f45d72afde1c6` |

Run for it: pytest, 2578 passed; lint and types clean; the licences of others; the window's
types, 84 unit and 62 end-to-end tests; the TypeScript SDK; Rust, 13 passed, clippy clean;
the bundle, 9 of 9; the SDKs against the packaged engine, 78 of 78; the offline check of the
packaged application (quick), passed; the signature; damaged documents of every format, none
failed. The benchmarks (the corpus, the held-out split, OCR, the documents), on the texts of
0.10.2: every figure is the same. With
the new texts about vehicles: the corpus 252 of 252, the held-out split 99.5% precision and
recall, and on scans vehicles' numbers are found less often (183 of 236, ADR 0038). The
search was driven with the keyboard in a macOS web view, in both keyboard layouts, against
the project's engine.

The built application was started on 2026-12-29: `/health` ok, engine 0.1.12, offline and
sandboxed. The search was not tried in its window, only as said above. Not run again:
FactRuEval, whose texts are not on this computer.

## 0.10.4 (2026-12-29)

The number of an ID card (удостоверение личности) is found in more ways of writing it (ADR
0040, BUG-008). **Up to 0.10.3 such a number stayed in the exported file without a warning
when its label was shortened ("удост-ие личности гражданина РК №", "уд. личн.", "УЛ"), when a
date stood before it, or when it was written in groups.** A document with ID card numbers
written that way, exported before, should be exported again. Categories that come with an
update are now looked for; one the person turned off stays off. The engine is 0.1.13; no new
packages, and the API and the SDKs are those of 0.10.3. The model pack is that of 0.1.0.

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.10.4_aarch64.dmg` | 225 136 238 bytes | `ce9fffe3ff26e7a9f2bf1bf2945f5f8276de921e347e386f719a8523237733bb` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 944 files | `266341aece1680d739cc9c96dcae74b1d0dfc35ad7369281a43a409adbad3952` |

Run for it: pytest, 2710 passed; lint and types clean; the licences of others; the window's
types, 86 unit and 63 end-to-end tests; the TypeScript SDK; Rust, 13 passed, clippy clean; the
bundle, 9 of 9; the SDKs against the packaged engine, 78 of 78; the offline check of the
packaged application (quick), passed; the signature; damaged documents of every format, 1320
cases, none failed. The benchmarks: the corpus 259 of 259; the held-out split 99.5% precision
and recall; the documents, 1057 of 1057 values removed; values found on held-out scans, 85.3%
on clean pages (0.10.3: 85.1%) and 82.3% on poor ones (82.1%).

The built application was started on 2026-12-29: `/health` ok, engine 0.1.13, offline and
sandboxed. Its window was tried only in a browser, not in the application. Not run again:
FactRuEval, whose texts are not on this computer.

## 0.10.5 (2026-12-31)

BUG-009 of the manual test: a PDF with slight damage, which other programs open, was refused as
if its reader had crashed. MuPDF's remarks about the damage were taken for a crash; 17 of 40
invented damaged PDFs were refused that way, now none (those that cannot be read are refused
for their real reason). Also BUG-010: "№" that OCR read as "Мо" is not taken for a name. The
engine runs from the source on Windows (ADR 0042); this application is for macOS as before.
The engine is 0.1.14; no new packages, and the API and the SDKs are those of 0.10.3. The model
pack is that of 0.1.0, and `scripts/download_models.py` fetches it (ADR 0041).

| File | Size | SHA-256 |
| --- | --- | --- |
| `Privacy Engine_0.10.5_aarch64.dmg` | 225 166 109 bytes | `70c2224f4d488a0f5e9ca235bb6e62031f079212111561b5d4ca447a30a913a5` |
| the packaged engine (`bundle.json`, `bundle_digest`) | 13 946 files | `5c0554b8ca1fc2d91835fc447c94318199bfef9a383dd4371d0a9dbdb3a34711` |

Run for it: pytest, 2738 passed, 12 for Windows skipped; lint and types clean; the licences of
others; the window's types, 86 unit and 63 end-to-end tests; the TypeScript SDK; Rust, 13
passed, clippy clean; the bundle, 9 of 9; the SDKs against the packaged engine, 78 of 78; the
offline check of the packaged application (quick), passed; the signature; damaged documents of
every format, 1320 cases, none failed. Of the same 300 damaged PDFs 266 are read now (0.10.4:
177), of 60 damaged JPEGs 55 (36). The benchmarks have the figures of 0.10.4: the corpus 259 of
259; the held-out split 99.5% precision and recall; the documents, 1057 of 1057 values removed;
values found on held-out scans, 85.3% on clean pages and 82.3% on poor ones.

The built application was started on 2026-12-31: `/health` ok, engine 0.1.14, offline and
sandboxed. Its window was tried only in a browser, not in the application. Not run again:
FactRuEval, whose texts are not on this computer.

## Afterwards

* Tag the release commit: `git tag -a v0.1.0 -m "MVP 0.1.0"`, then `git push origin v0.1.0`.
* No GitHub release with the `.dmg` before "Blocking distribution" is settled.
