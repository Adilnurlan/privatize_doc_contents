# 0023. Hostile documents: a probe in a child process, checks before decoding, a fuzzer

Status: accepted, 2026-12-24 (Phase 5, step 3).

## Context

Finding 7 of the threat model ([ADR 0021](0021-threat-model.md)): a document can be
built to exhaust the computer, or to break the engine, when it is read. The engine
already had limits:

* ZIP entries, part and total sizes, compression ratio;
* no DTD or entities, and no DOCTYPE;
* PDF pages;
* image pixels;
* text and CSV sizes.

These were checked before this step:

* **A PDF stream bomb.** A 0.25 MiB PDF whose content stream inflates to 256 MiB took
  2.4 s to read. No limit stopped it, and files of up to 200 MiB are accepted.
* **Images.** The pixel limit of image files and of images in DOCX and XLSX was checked
  after decoding. A small PNG can declare billions of pixels.
* **CSV.** It needed no compression to become a memory bomb: 2 MB of one-character
  lines made a million blocks and took about 3.8 GB of memory.
* **Detection on text built against it.** Three places took time growing with the
  square of the text's length:
  - card numbers: each digit group read every group after it;
  - propagation: each repeated value read every value already in its block;
  - spaCy's tokenizer, on a long word full of colons.

  For example, 80 KB of `12 12 12 …` took 29 s; at 1 MB that grows to hours.
* **Damaged files crashed the engine instead of being refused.** These came from the
  fuzzer and the tests of this step:
  - MuPDF errors (`RuntimeError`, `FzErrorFormat`, `ValueError`) went through the PDF
    reader and exporter;
  - a ZIP entry with a wrong checksum raised `BadZipFile`.

## Decision

### A probe in a child process

Before the engine reads a file from outside (`load_untrusted`: the CLI and the API), a
child process reads it the same way (`engine/core/pipeline/probe.py`,
`engine/probe_worker.py`). This covers every format.

* **The child.**
  - It runs `python -I -m engine.probe_worker FORMAT SUFFIX`, with the document on
    stdin.
  - It gets no file name (only a plain suffix such as `.pdf`) and an environment of
    `PATH` and `LC_ALL` only. Its stderr is discarded.
  - It blocks the network first and logs nothing.
  - On macOS it runs in the sandbox that denies network access and file writes, the
    same one as Tesseract (now `engine/sandbox.py`).
* **No OCR and no models.** Images and scanned pages are decoded and rendered as for
  OCR, then given to an engine that reads nothing.
* **Limits.** 60 s and 2048 MiB by default (`PRIVACY_ENGINE_PROBE_SECONDS`,
  `PRIVACY_ENGINE_PROBE_MEMORY_MB`).
  - The parent measures the child's memory every 20 ms: the physical footprint on
    macOS (`proc_pid_rusage`), the resident size on Linux. Elsewhere only time is
    limited.
  - macOS does not enforce `RLIMIT_AS`, and a watchdog thread in the child would wait
    for the GIL while MuPDF holds it. That is why the parent watches.
* **The result.**
  - Past a limit the child is killed, and the document is refused with
    `DocumentTooComplex`: `document_too_complex` in the API, a message in the CLI and
    the window.
  - When the child crashes (a signal, a non-zero exit, no `done`), the document is
    refused too: the same crash inside the engine would stop it.
  - When the child finishes, however its reading ended, the engine reads the document
    itself. A document the parser refuses is then refused with its real error.
* **The cost.** Reading happens twice, plus about 0.3 s for the child. OCR is not
  repeated.

### Checks inside the engine

* **Images.** The size an image declares (PNG IHDR, JPEG SOF) is read without decoding
  and checked against 200 million pixels before MuPDF decodes it. A decoded image of
  another size is refused.
* **Damaged files.**
  - MuPDF's errors anywhere in reading, checking or exporting a PDF become a document
    error (`mupdf_errors`). OCR's own errors are left alone.
  - Unreadable ZIP entries become a document error.
* **Quadratic time removed:**
  - card numbers read at most the five groups a layout can take;
  - propagation keeps a block's spans sorted and looks only near a span;
  - in a word longer than 1000 characters, spaCy's pipeline sees spaces instead of
    colons. The text keeps its length, so offsets stay the same, and the recognizers
    read the original text.

  After this, every text in the measurement grew linearly: four times the text took
  four times as long.
* **A time limit for detection.** Detection checks, between pieces of text, that it
  has not run past `EngineSettings.max_seconds`: 30 minutes, or
  `PRIVACY_ENGINE_DETECTION_SECONDS`. Past it, it stops with `AnalysisTooLong`:
  `analysis_too_long` in the API, a message in the CLI and the window, and nothing is
  written.
  - Detection is linear but model-bound: dense names run at a few kilobytes a second
    on the XLM-R model. The probe does not cover detection, which runs after it.
  - The limit is checked between pieces of text, so one huge piece of text can still
    run past it.

### Per-call regex timeouts: not used

The plan named timeouts on regular expressions.

* Presidio's pattern recognizers already pass one.
* The engine's own 134 regex calls are covered differently:
  - a measurement on 13 adversarial texts, which found and removed the quadratic
    places;
  - the detection time limit.
* A timeout per call would make a recognizer silently find nothing on a slow text.
  That is a miss nobody sees, which is worse than refusing the document.

### A fuzzer of our own

`engine/evaluation/fuzz.py` mutates the synthetic corpus documents and an invented PNG
and JPEG. Each case is reproducible from its seed and number.

* **Mutations:**
  - bytes;
  - XML inside DOCX and XLSX: tags dropped or repeated, deep nesting, huge attributes,
    entities with a DOCTYPE, extreme numbers;
  - ZIP entries dropped or duplicated;
  - PDF keys made extreme, keywords removed, objects repeated;
  - declared image sizes.
* **The oracle.** It reads the case with the probe, detects with the deterministic
  recognizers and exports. A case fails when:
  - an exception other than a document error is raised;
  - a seed's value appears in the log or an error message;
  - the case takes too long.
* **Where it runs.**
  - pytest runs 6 cases for 6 seeds, plus the cases found so far.
  - `scripts/fuzz_documents.py` runs long passes; it can save failing inputs, which
    hold invented values only.
* hypothesis is already a dev dependency. A mutation fuzzer over real documents finds
  parser bugs that generated small inputs do not, and it needs nothing new.

### Temporary files

* Outputs are written through a temporary file in the target folder. It has the
  output's mode (0600 for private files) before any byte is written, and it is removed
  on any failure.
* A process killed with `kill -9` leaves it behind: nobody is left to remove it. It
  holds only the anonymized output, never the originals.
* The probe writes nothing: the document goes through a pipe.

## Consequences

* Each document is read twice. The second reading is the engine's own, so the probe
  cannot change what is detected.
* A legitimate document that needs more than 2 GiB to read is refused, with a message
  that names the limit and the variable that raises it. For example, a CSV of several
  million cells, which would not be reviewable anyway.
* The packaged application (step 7) must start the worker with its own Python. The
  probe uses `sys.executable`, and step 7 checks it again.
* MuPDF writes some of its messages to stderr. The engine silences them
  (`engine/safe_logging.py`), and the probe child's stderr is discarded.
* Memory per block is still large (about 1 KB in text, 2 to 3 KB in CSV), and the
  probe bounds it. Making blocks smaller is not part of this step.
