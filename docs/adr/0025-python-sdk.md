# 0025. The Python SDK: the standard library only, the server's proof first

Status: accepted, 2026-12-24 (Phase 5, step 5).

## Context

Developers integrate the engine through its local API (Phase 3). Each client needs to
do the same things right:

* find the token;
* check that the program on the port is the engine before sending the token
  ([ADR 0021](0021-threat-model.md));
* never reach anything but loopback;
* wait for jobs;
* turn the engine's error codes into something a program can handle.

The desktop application does this in Rust and TypeScript. A Python developer had to
write it again.

## Decision

`packages/python-sdk` holds `privacy-engine-sdk`, imported as `privacy_engine_sdk`.
The name `privacy_engine` is not used: the engine's distribution is called
`privacy-engine`, though its module is `engine`.

### No dependencies

The SDK runs in other people's programs. Each dependency would be one more package in
their environment and one more possible network call. The standard library covers it:

* `http.client` for HTTP;
* `hmac` for the proof;
* `dataclasses` for the models.

Python 3.10 or newer, checked by ruff's target version. The tests run on the engine's
3.12. A test imports the SDK with no site-packages at all and checks that only standard
modules are loaded.

### Loopback only, the proof first

* **Address.** The host is fixed: `127.0.0.1`. `http.client` is used directly, so:
  - no proxy variable is read, and a test sets them all to a recording server;
  - no redirect is followed;
  - no name is resolved.
* **The proof.** Before the first request with the token, the client asks
  `/handshake` with a random nonce and compares the HMAC in constant time. A program
  that cannot prove the token never receives it.
* **The token.** It is read by the engine's own rules:
  - the data folder is found as the engine finds it;
  - a link, a file others can read, a file of another user or a damaged file is
    refused.
* **Restart.** When the engine restarts, it writes a new token. On `401` the client
  reads the token again and repeats the proof, once. A token given by the caller is
  never re-read.
* **Values.** Nothing is logged. Fields that can hold a document's text are left out of
  `repr`:
  - an entity's value;
  - a block's text;
  - sheet and file names;
  - restored text.

### The SDK does not start the engine

The desktop application or `privacy-engine serve` runs it. Starting it would mean
finding an installation, which the packaged sidecar decides (step 7). `wait_ready()`
waits for an engine that is starting.

### Models and errors

* **Answers.** They become frozen dataclasses:
  - unknown fields are ignored, so an older SDK works with a newer engine;
  - a test compares every model's fields with the API's schemas;
  - the report is typed at the top, and its full JSON stays in `data`.
* **Errors.** HTTP errors map to classes by status. Failed jobs map by the engine's
  code: `DocumentTooComplex`, `PendingReview`, `ExportRefused` and others, all
  subclasses of `JobFailed`.
* **Synchronous only.** Async code uses `asyncio.to_thread`.

### Tests against a real engine

`tests/sdk` starts `privacy-engine serve` with its own data folder and a test key file.
On macOS it runs in the engine's sandbox, as the application starts it. The tests cover:

* the review workflow: decisions, a value added by hand, export with a mapping,
  restore;
* `process` in both modes;
* the error codes;
* the token: a wrong one, a restart;
* `wait_ready` on an engine that is starting.

Fake servers on loopback cover:

* an impostor, which gets no token;
* proxies, which are never used;
* a job that does not finish in time.

The SDK is tested from its source: `pythonpath` in pytest's settings, `mypy_path` for
mypy (strict). It is not a workspace member, so `uv.lock` does not change.

## Consequences

* A Python program gets the same protections as the desktop application without
  writing them.
* The models must follow the API. The field comparison test fails when a schema
  changes, and the SDK is updated with it.
* The SDK is not published. It is built from the repository (`hatchling`) until a
  release decides where it goes. The TypeScript SDK (step 6) follows the same rules.
* Python 3.10 and 3.11 are not run, only checked for syntax.
