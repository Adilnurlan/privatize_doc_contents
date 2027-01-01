# Phase 5: security and API

Status: plan approved by the project owner on 2026-12-24; steps 1 to 8 done (Phase 5
complete, MVP 0.1.0).

The core of the local API was built in Phase 3 (ADR 0011):

* loopback only;
* a token on every request;
* Host and Origin checks;
* restricted paths;
* no values in logs or errors.

Phase 5 adds what makes the MVP release:

* reversible mappings, encrypted on the device;
* defences against hostile documents;
* offline behaviour checked by the operating system, not only inside the process;
* the SDKs;
* a packaged application.

## Plan

1. **Threat model.** An ADR covers four things:
   - the assets: documents, detected values, mappings, the token;
   - the adversaries: other users of the computer, web pages in a browser on it, hostile
     documents, other programs of the same user;
   - what is defended and what is not;
   - an audit of what exists against it. Findings are fixed in this step when small, or
     placed in a later step.
2. **Reversible mappings, encrypted on the device.**
   - Storage: placeholder → original in SQLite, each record sealed with AES-GCM. The
     key is in the macOS Keychain.
   - Main use: restore the originals in an AI service's answer that carries the
     placeholders. Available as `restore` in the CLI, an API endpoint and a screen of
     the application.
   - Mappings are never part of an export, and a test checks this.
   - Deletion: per document, all at once, and after the retention period.
3. **Hostile documents.**
   - Inputs: zip bombs in DOCX and XLSX, XML bombs, huge or broken PDFs, decompression
     bombs in images, deep nesting.
   - Limits on size, pages and time, with a clear error instead of a hang.
   - A mutation fuzzer of our own, with no new dependency.
   - Temporary files: their permissions, and their removal on failure.
4. **Offline behaviour checked by the operating system.**
   - The whole workflow runs under `sandbox-exec` with the network denied by the kernel:
     every format, OCR, the server.
   - `lsof` shows that the engine listens only on loopback and opens no outgoing
     connection.
   - The dependencies are audited for calls home (spaCy, Presidio, tokenizers,
     onnxruntime).
   - `scripts/verify_offline.sh` runs the checks and writes a report.
5. **Python SDK** (`packages/python-sdk`).
   - A client of the local API on the standard library only.
   - Typed models; the token read from the application's file.
   - Tests against a real server.
6. **TypeScript SDK** (`packages/typescript-sdk`).
   - Strict TypeScript on `fetch`, with no dependencies.
   - The desktop application moves to it, so the API has one client.
   - Tests against a real server.
7. **Packaging and the MVP release.**
   - The engine becomes a self-contained Tauri sidecar on python-build-standalone,
     with no `uv` and no project checkout.
   - Models (about 2.5 GB) are not in the installer. They are downloaded in a separate
     step with the user's consent and checked against checksums; after that everything
     works offline.
   - `.app` and `.dmg` builds, without signing for now.
   - The security tests and the offline check run again on the built application.
8. **Closing.**
   - A report of the security tests and a release checklist.
   - The results in this document; the README.

## Decisions of the plan

* Mappings are saved only when the user ticks it at export; off by default. This
  agrees with Phase 3's "no history".
* The key is in the macOS Keychain through `keyring` (MIT), and records are sealed with
  `cryptography` (Apache-2.0 / BSD). Both are new dependencies, and their licenses and
  their own dependencies are checked before they are added.
* Retention: 30 days by default, changeable in the settings, and "delete all".
* Packaging is in Phase 5. The build is not signed or notarized (that needs an Apple
  Developer account): macOS asks for confirmation on the first start.
* Order: 1 to 8 as above.

## Step 1: threat model and audit

Decision, the model and every finding: [ADR 0021](../adr/0021-threat-model.md).

| Module | Change |
| --- | --- |
| `engine/api/security.py` | `GET /api/v1/handshake`: the server's proof of the token; `new_token`; the data folder must be private |
| `engine/api/server.py`, `engine/cli/main.py` | a new token at each start, once the port is held |
| `engine/safe_logging.py` | a library's message withheld; tracebacks without exception messages; warnings without their text; MuPDF silent |
| `engine/offline.py` | datagrams and every name lookup blocked |
| `apps/desktop/src-tauri/src/engine.rs` | the proof checked (HMAC-SHA256 on the build's `sha2`, a random nonce) before the window gets the token |
| `apps/desktop/src/api/client.ts` | the connection asked for again after the engine stopped answering or refused the token |

The Rust crates used for the proof (`sha2`, `getrandom`, `serde_json`) were already in
the application's build; they are now direct dependencies, and nothing was downloaded.

Fixed:

* another user posing as the engine on its port;
* values in the log through library tracebacks;
* gaps in the network guard;
* a data folder others could write to.

Placed in later steps:

* analysis files with originals (step 2);
* native code and the network (step 4);
* time and stream limits for hostile documents (step 3);
* the engine started from the project (step 7).

## Step 2: reversible mappings

Decision and details: [ADR 0022](../adr/0022-reversible-mappings.md).

| Module | Change |
| --- | --- |
| `engine/core/anonymization/mapping.py` | the mapping of an export (placeholder → type, originals); `restore` |
| `engine/storage/keys.py` | the storage key in the system's key store (`keyring`, allowed backends only); a key file for tests |
| `engine/storage/sealed.py` | AES-256-GCM sealing with a context bound to each record |
| `engine/storage/mappings.py` | the encrypted SQLite store: save, list, entries, delete, delete all (with the key), expiry |
| `engine/core/pipeline/files.py` | analysis files sealed with the storage key (`.analysis`); 0600 restored text |
| `engine/api/app.py`, `service.py`, `schemas.py` | `save_mapping` and `mapping_days` on export; `/mappings` routes; `key_store` in health |
| `engine/cli/main.py` | `--save-mapping`, `--keep-days`; `restore`; `mappings list / delete / delete-all`; the key store in `doctor` |
| `apps/desktop` | the export checkbox; the "Восстановление" screen; retention and "delete all" in the settings |
| `tests/conftest.py` | every test uses its own data folder and a key file; reaching the keychain fails the test |

Checked:

* no original in the store file, in logs, or beside the output;
* nothing is written when the key store is unavailable;
* a failed write takes its mapping away;
* expiry and deletion work, and "delete all" removes the key;
* records are bound to their id and dates;
* unsafe backends are refused.

The real macOS Keychain was checked once by hand, under a separate service name that
was then deleted.

Finding 5 of ADR 0021 (unencrypted analysis files) is fixed.

## Step 3: hostile documents

Decision and measurements: [ADR 0023](../adr/0023-hostile-documents.md).

| Module | Change |
| --- | --- |
| `engine/core/pipeline/probe.py`, `engine/probe_worker.py` | every file from outside is read first by a child process (sandboxed on macOS), killed past 60 s or 2 GiB |
| `engine/core/pipeline/documents.py` | `load_untrusted`: the probe, then the engine's own reading (CLI and API) |
| `engine/sandbox.py` | the macOS sandbox, shared by Tesseract and the probe |
| `engine/ocr/images.py` | the declared size of a PNG or JPEG checked before decoding |
| `engine/parsers/pdf.py`, `engine/exporters/pdf.py` | MuPDF's errors on damaged files become document errors |
| `engine/parsers/ooxml/package.py` | unreadable ZIP entries become document errors |
| `engine/recognizers/common/payment_card.py`, `engine/core/detection/propagation.py`, `engine/core/detection/nlp_engine.py` | quadratic time removed |
| `engine/config.py`, `engine/core/detection/analyzer.py` | a time limit for detection (30 min) |
| `engine/evaluation/fuzz.py`, `scripts/fuzz_documents.py` | a mutation fuzzer of the synthetic documents |

Tests:

* bombs of every kind: ZIP, lying sizes, XML, PDF streams and structures, images, CSV;
* the probe's limits, crashes and what the child is given;
* the sandbox's denial of network access and file writes;
* the API's and CLI's errors;
* temporary files on failure;
* a short fuzz run, and the cases the fuzzer found.

The fuzzer found MuPDF errors passing through the engine and a ZIP checksum error; all
are now refusals.

## Step 4: offline behaviour checked by the operating system

Decision and measurements: [ADR 0024](../adr/0024-offline-checked-by-the-os.md).

| Module | Change |
| --- | --- |
| `engine/sandbox.py` | `ENGINE_PROFILE` (loopback listening only, the resolver closed); `process_sandboxed()` |
| `apps/desktop/src-tauri/src/engine.rs` | the application starts the engine in that profile on macOS |
| `engine/offline.py` | the guard counts refused attempts by kind |
| `engine/api/schemas.py`, `engine/api/app.py`, `engine/cli/main.py` | `/health` and `doctor`: refused attempts, whether the kernel's sandbox is on |
| `apps/desktop/src/offline.ts`, `src/components/EngineStatus.tsx` | the offline status: a warning on a refused attempt; the sandbox in its tooltip |
| `engine/ocr/tesseract.py` | Tesseract's name says when it runs in the engine's sandbox |
| `engine/evaluation/network_walls.py` | the sandbox's self-check, without sending anything |
| `engine/evaluation/network_audit.py`, `docs/security/network-code.toml` | runtime packages with network code, and the reviewed list |
| `scripts/verify_offline.sh`, `scripts/verify_offline.py` | the whole workflow in the sandbox, with an audit hook and `lsof` |

Tests:

* the guard's counts;
* `/health`'s new fields;
* the profile:
  - it is the same in Python and Rust;
  - every wall holds inside it;
  - the checks find a resolver left open;
* a sandboxed engine started as the application starts it does its work and refuses
  nothing;
* the reviewed list is current;
* the window's offline status (unit tests);
* the launch command (Rust).

The first check found that the name resolver went around a profile that allowed Unix
sockets: DNS queries would have left through `mDNSResponder`. The profile closes it.
The full run found no network attempt.

## Step 5: Python SDK

Decision: [ADR 0025](../adr/0025-python-sdk.md). Usage: `packages/python-sdk/README.md`.

| Module | Change |
| --- | --- |
| `packages/python-sdk/src/privacy_engine_sdk/client.py` | `Client` and `Document`: analyze, review, redact, process, jobs, mappings, restore |
| `packages/python-sdk/src/privacy_engine_sdk/_http.py` | HTTP to 127.0.0.1 only, with no proxy and no redirect |
| `packages/python-sdk/src/privacy_engine_sdk/_token.py` | the token file, by the engine's rules |
| `packages/python-sdk/src/privacy_engine_sdk/models.py`, `errors.py` | the answers as dataclasses; the errors by the engine's codes |
| `pyproject.toml` | pytest and mypy see the SDK's source |

Tests (`tests/sdk`):

* against a real engine (sandboxed on macOS):
  - the review workflow with a mapping and a restore;
  - `process` in both modes;
  - the error codes;
  - the token on a restart;
  - `wait_ready`;
* fake servers: an impostor gets no token, proxies are not used, a job's time limit;
* the token file refused when unsafe or damaged;
* the models against the API's schemas;
* the standard library only.

## Step 6: TypeScript SDK

Decision: [ADR 0026](../adr/0026-typescript-sdk.md). Usage: `packages/typescript-sdk/README.md`.

| Module | Change |
| --- | --- |
| `packages/typescript-sdk/src/client.ts` | `Client` and `Document`: the proof, reconnecting, jobs, review, export, mappings |
| `packages/typescript-sdk/src/node.ts` | Node.js: the token file by the engine's rules, `node:http` to 127.0.0.1 |
| `packages/typescript-sdk/src/fetch.ts` | a window: `fetch` with no redirect, cache or credentials |
| `packages/typescript-sdk/src/proof.ts`, `errors.ts`, `types.ts` | the proof by WebCrypto; the errors by the engine's codes; the API's types |
| `apps/desktop/src/api/*` | the window calls the API through the SDK, and checks the proof itself |
| `packages/python-sdk/.../_http.py` | `engine_unreachable` when nothing answers, as in TypeScript |

Tests:

* the SDK against fake engines:
  - an impostor gets no token;
  - proxies are not used;
  - a restart, and an engine that stops answering;
  - error and job codes, batches;
  - the token file;
* the SDK against a real engine (sandboxed on macOS), from pytest;
* the types against the API's schemas;
* the window: its connection, and its end-to-end tests unchanged.


## Step 7: packaging and the MVP release

Decision: [ADR 0027](../adr/0027-packaging.md).

**One change to the plan.** Models are not downloaded (until 2026-12-30: a script does it now,
[ADR 0041](../adr/0041-models-download.md)). The Kazakh NER model is our own ONNX export, and
it had no host then: the repository was private, and Hugging Face has only the PyTorch
original. So the models travel as a **model pack**, a file. A computer that
has them makes the pack, and the application installs it. The engine checks every
file against the hashes this release ships with. Downloading would add network code
and a host, for the same result. It can be added later as a separate, consented step
that saves the same pack.

| Module | Change |
| --- | --- |
| `scripts/build_engine_bundle.py` | the packaged engine: python-build-standalone, the locked wheels and the engine, offline; trimmed, compiled, searched for this computer's paths; `bundle.json`, `THIRD_PARTY.md` |
| `apps/desktop/src-tauri/tauri.release.conf.json`, `npm run release` | `.app` and `.dmg`, the engine in `Resources/engine`, ad-hoc signature |
| `apps/desktop/src-tauri/src/engine.rs` | the packaged engine first (`python3 -I -B -m engine.cli.main`), the `.venv` only in a development build; `install_models`, restart |
| `engine/models/pack.py`, `release_models.json`, `scripts/pin_models.py` | the model pack: made from the store; installed only if every file is this release's |
| `engine/cli/main.py` | `models pack`, `models install` |
| `engine/api` (`/health`), both SDKs | `models`: NER and OCR models `verified`, `missing` or `damaged`; Tesseract present |
| `apps/desktop/src` | "Настройки → Модели": the state, "Установить из файла…"; a warning on the dashboard without the NER model |
| `engine/evaluation/bundle.py`, `scripts/verify_offline.py` | the bundle's digest; `--engine-python` / `--app` runs the offline check on the packaged engine |
| `engine/core/pipeline/probe.py`, `network_walls.py` | `-B` for child interpreters |

Results on the built application (Apple silicon, macOS 26.5):

- **Size.** The `.app` is 585 MB, the `.dmg` 214 MB and the model pack 616 MB. The
  bundle holds 85 packages and 13 904 files.
- **The packaged engine runs alone.** `doctor` passes with an empty environment. The
  application starts it from `Resources` in the sandbox: `/health` reports
  `sandboxed: true` and the models `verified`, and the window connects after the
  proof. Closing the application stops the engine.
- **The offline check on the packaged engine passes:**
  - 20 documents, 1 332 detections;
  - all CLI commands;
  - 22 of 22 API jobs;
  - no outbound event;
  - `lsof` saw only loopback in 408 samples of 94 processes, the probe's workers
    included;
  - 30 of 85 packages have network code, all of it reviewed;
  - the bundle's digest is unchanged after the run.
- **The SDK tests** (Python and TypeScript) pass against the packaged engine.
- **The seal holds.** `codesign --verify --deep --strict` passes after the
  application has run.
- **The model pack, made by the packaged engine:**
  - it installs into an empty store, and `doctor` then passes;
  - a pack with one changed byte inside `model.onnx` is refused, and the store stays
    empty.

Tests:

* the model pack, each case changing nothing in the store:
  - links and folders;
  - names not on the list, `../`, absolute paths;
  - sizes and hashes that differ;
  - repeated, missing and truncated files;
  - compressed or other files;
* the release list against the engine's model directories, and the CLI;
* the bundle's digest and the build's checks on a small tree;
* when they are built: the bundle's record, that it runs its own code and has no pip,
  that it holds no path of this computer, and the application's seal;
* Rust: the packaged engine comes first, and a release build does not look elsewhere;
* the window: the model lines, and the models card end to end.

Open, for the release (step 8's checklist):

* **The PyMuPDF licence** (AGPL-3.0 or commercial) must be settled before the
  application is given to anyone.
* **No notarization.** Gatekeeper asks once, through "Open Anyway".
* **OCR on another Mac** needs `brew install tesseract`.

## Step 8: closing

Documents:

* the security and quality report, `docs/security/mvp-security-report.md`;
* the release checklist, `docs/release-checklist.md`;
* the offline check's reports, `docs/security/reports/`.

The audit of steps 5 to 7 found two low issues, fixed here:

* **A model pack could make the installer read a large extended tar header into
  memory**, or wait for ever on a FIFO. Headers are now walked before `tarfile` reads
  the pack, and only a regular file is accepted.
* **The installer could create the data folder 0755** when it ran first. The folder is
  now made private first.

Finding 8 of ADR 0021 (the engine started from the project's `.venv`) is closed by
step 7.

## Phase 5 results

Measured on 2026-12-24 on the built application. Details, and what each figure means:
`docs/security/mvp-security-report.md`.

* **The twelve security requirements of `CLAUDE.md`** are met. The kernel's network
  sandbox is macOS's, and the release is macOS only.
* **The offline check passes** with the project's environment and with the packaged
  engine:
  - 20 documents in every format, including OCR;
  - the CLI and 22 API jobs;
  - no outbound event, and `lsof` saw only loopback;
  - the packaged engine was unchanged after its run.
* **Hostile input:**
  - the fuzzer: 1 080 cases over 18 seeds, and 2 000 more on two seeds, 0 failed;
  - hostile model packs are refused without a change to the store.
* **Detection quality is unchanged from Phase 4**; no rule changed:
  - held-out: P 99.5 %, R 99.4 %;
  - deterministic identifiers 100 %, phones 97.1 % on exact spans (100 % removed);
  - names on FactRuEval 92.0 % exact;
  - OCR: 86.0 % of values found on clean scans, 82.7 % on poor ones;
  - approved values removed from exported files: 100 %.
* **The packaged engine's speed and memory.** It answers 2.4 s after start. A document
  takes 0.3 s to 7.4 s, depending on its format. Peak memory is 1.9 GB.

Not done in Phase 5, and why:

* **Downloading the models.** The model pack instead (ADR 0027).
* **Notarization.** It needs an Apple Developer account.
* **Intel Macs, Windows, Linux.** Not built or checked.
* **The PyMuPDF licence.** The project owner's decision; it blocks distribution, not
  use.
