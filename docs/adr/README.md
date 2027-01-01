# Architecture decision records

One file per decision that shapes the engine: what was decided, why, what it costs, and
what was rejected. A decision is changed by a new record that supersedes the old one,
not by editing it. Phase write-ups (`docs/architecture/`) describe what was built.

| # | Decision | Status |
|---|---|---|
| [0001](0001-presidio-as-framework.md) | Presidio as a framework, with our own recognizers | Accepted |
| [0002](0002-local-models-only.md) | Models are local, verified, and never downloaded at run time | Accepted |
| [0003](0003-kazakh-ner-xlmr.md) | Kazakh names: XLM-RoBERTa fine-tuned on KazNERD, run with ONNX | Accepted |
| [0004](0004-verify-before-writing.md) | Every output is verified before it is written | Accepted |
| [0005](0005-parser-exporter-surfaces.md) | Per format: parser, exporter and verification surfaces around one IR | Accepted |
| [0006](0006-ooxml-patched-in-place.md) | DOCX and XLSX are patched in place, not saved by python-docx or openpyxl | Accepted |
| [0007](0007-pymupdf-redaction.md) | PDF: PyMuPDF with real redaction, pinned below 2 | Accepted; licence: 0036 |
| [0008](0008-uninspectable-content-blocks-export.md) | Content that cannot be inspected blocks the export | Accepted |
| [0009](0009-identity-metadata.md) | Identity metadata is removed; author names are candidates | Accepted |
| [0010](0010-reports-without-values.md) | Reports carry counts and warnings, never values | Accepted |
| [0011](0011-local-api-core-in-phase-3.md) | The core of the local API moves from Phase 5 to Phase 3 | Accepted |
| [0012](0012-scope-of-new-categories.md) | Scope of the new categories: rules first, street-level addresses | Accepted |
| [0013](0013-fastapi-telemetry-off.md) | FastAPI and uvicorn for the local API, with FastAPI's telemetry off | Accepted |
| [0014](0014-russian-names-xlmr.md) | Russian names: the XLM-R KazNERD model, spaCy as the fallback | Accepted |
| [0015](0015-name-forms-by-rules.md) | Forms of names by rules, not pymorphy3; one placeholder per person | Accepted |
| [0016](0016-kazakh-latin.md) | Kazakh in the Latin alphabet: read through a Cyrillic transliteration | Accepted |
| [0017](0017-country-identifiers.md) | Identity documents of Kazakhstan, Russian identifiers: separate types, checksums, labels | Accepted |
| [0018](0018-ocr-tesseract.md) | OCR of scanned PDF pages: Tesseract 5, values removed from the image pixels | Accepted |
| [0019](0019-text-in-images.md) | Text in images: image files and images in DOCX, XLSX and PDF read with OCR | Accepted |
| [0020](0020-other-script-and-english-names.md) | Words of the other script inside a sentence; English name forms by rules | Accepted |
| [0021](0021-threat-model.md) | Threat model, and the audit of Phases 1 to 4 against it | Accepted |
| [0022](0022-reversible-mappings.md) | Reversible mappings, encrypted on the device (Keychain key, AES-GCM); encrypted analysis files | Accepted |
| [0023](0023-hostile-documents.md) | Hostile documents: a probe in a child process with limits, checks before decoding, a fuzzer | Accepted |
| [0024](0024-offline-checked-by-the-os.md) | Offline behaviour checked by the operating system: the engine in macOS's sandbox, a check script, reviewed network code | Accepted |
| [0025](0025-python-sdk.md) | The Python SDK: the standard library only, loopback only, the server's proof before the token | Accepted |
| [0026](0026-typescript-sdk.md) | The TypeScript SDK: one client for Node.js and the window, with no dependencies | Accepted |
| [0027](0027-packaging.md) | Packaging: the engine inside the application, the models as a checked file | Accepted |
| [0028](0028-painted-areas.md) | Areas of pages painted over by hand, on the real page | Accepted |
| [0029](0029-page-after.md) | The page after, drawn by the export's own code | Accepted |
| [0030](0030-tables-in-the-review.md) | Tables in the review, put together from cells; only what is near the view is drawn | Accepted |
| [0031](0031-approximate-pages-of-docx.md) | Approximate pages of DOCX, from the marks Word leaves | Accepted |
| [0032](0032-how-the-text-looks.md) | How the text looks in the review: headings, lists, bold text, pictures | Accepted |
| [0033](0033-qr-codes.md) | QR codes on pages, in image files and in pictures inside DOCX and XLSX: read in a child process, painted over whole; hidden layers of a PDF | Accepted |
| [0034](0034-tables-of-a-pdf.md) | Tables of a PDF, put together from the lines on the page and read cell by cell | Accepted |
| [0035](0035-reading-ahead.md) | The names' model reads several texts at once | Accepted |
| [0036](0036-licence.md) | The project is under the AGPL-3.0; licences of others listed | Accepted |
| [0037](0037-values-over-lines-and-blocks.md) | The lines of a paragraph of a PDF are one block at any spacing; a value may run over two blocks | Accepted |
| [0038](0038-vehicles.md) | Numbers of vehicles: the plate, the VIN or body number, the registration certificate | Accepted |
| [0039](0039-search-in-the-review.md) | A search in the document, in the review: the window looks for the text, the engine says where it is on the pages | Accepted |
| [0040](0040-id-card-numbers.md) | Numbers of ID cards: more labels, groups of digits, and far from the label | Accepted |
| [0041](0041-models-download.md) | The models can be downloaded from a release of the project: by a script, not by the engine | Accepted |
| [0042](0042-engine-on-windows.md) | The engine on Windows: access control lists, the guard, child processes; no wall of the system yet | Accepted |
| [0043](0043-window-in-a-browser.md) | The window in a browser on this computer: files sent to the engine and back in memory, a code that works once | Accepted |
