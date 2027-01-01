# 0021. Threat model, and the audit of Phases 1 to 4 against it

Status: accepted, 2026-12-24 (Phase 5, step 1).

## Context

CLAUDE.md makes security a functional requirement. Each phase so far added the defences
its own part needed:

* the network guard (Phase 1);
* applied PDF redaction and export verification (Phase 2);
* the local API's token, Host, Origin and path checks (Phase 3);
* the OCR sandbox (Phase 4).

There was no single statement of what is protected, from whom, and what is not. Phase 5
adds reversible mappings, SDKs and a packaged application, and each of those needs
that statement first.

## What is protected

| Asset | Where it is |
| --- | --- |
| Source documents | the user's files; read into the engine's memory, never copied elsewhere |
| Detected values and analyses | the engine's memory (API, at most 16 documents); analysis files the CLI writes when asked (`analyze --output`) |
| Reversible mappings (step 2) | the encrypted local store |
| The API token | `api-token` in the data folder |
| The truth of "anonymized" | the export report and verification: a document must not be called clean when it is not |
| Models | the model folder; their integrity decides detection quality |

## From whom

| Adversary | Can | Defence |
| --- | --- | --- |
| The network | reach the computer's addresses | the engine listens on 127.0.0.1 only and sends nothing out (no cloud, no telemetry) |
| A web page in a browser on the computer | send requests to 127.0.0.1, rebind its own name to 127.0.0.1 | Host and Origin checks, a bearer token that no browser sends by itself, CORS only for the application |
| Another user of the computer | read files others may read, listen on a free port | private files and folders (0600 / 0700, owner checked), the token, the server's proof (below) |
| A hostile document | anything a parser can be led to do | limits, no DTDs, no external references, OCR in a sandbox; step 3 adds the rest |
| A library the engine uses | log values, reach the network | logs without library messages or exception text, the network guard, the operating system's sandbox (step 4) |
| The AI service the output is sent to | read the output | everything approved is removed and verified; review is required, because detection is never complete |

**Out of scope:**

* programs that run as the same user: they can read the same files and the engine's
  memory;
* an administrator or root;
* someone at an unlocked computer;
* malware;
* a dependency compromised before it was pinned. `uv.lock` pins hashes, and model files
  are checked against their manifests.

## The audit

Findings 2 and 3 were reproduced before they were fixed. Findings 1 and 4 follow from
the code; tests of the fixes cover them.

### Fixed in this step

1. **Another user can pose as the engine** (high). The application sent the token, then
   paths, decisions and values typed by the user, to whatever listened on
   127.0.0.1:8765. Ports above 1024 are open to every user, so another account could
   take the port while the engine was not running. Fixes:
   - `GET /api/v1/handshake?nonce=…` answers, without the token, with
     HMAC-SHA256(token, "privacy-engine handshake v1\n" + nonce);
   - the application (Rust) checks this proof before it gives the token to its window;
   - the window asks again, so the proof is checked again, after the engine stops
     answering or refuses the token, and at each poll (every 15 seconds) while the
     engine the application started is not running;
   - the server makes a new token each time it starts, once it holds the port. A token
     that leaked stops working at the next start.

   What remains: the engine can die while the window is open, and another user's program
   can take the port before the next poll. Then the requests in those seconds go to that
   program. The window notices within 15 seconds, and the token sent there no longer
   works after the next start.
2. **Values reached the log through library messages** (medium). Starlette re-raises an
   exception after the engine's handler, so uvicorn logged it with its traceback. An
   invented "Секретов Секрет … 900101300126" raised in a route appeared in the log. Fixes:
   - a library's message is withheld, and its logger, level and exception type are kept;
   - tracebacks keep their frames and exception types, without messages;
   - Python warnings are logged by category and place;
   - MuPDF's own messages to stderr are off.
3. **Gaps in the network guard** (low; defence in depth). Python's UDP `sendto` and
   `sendmsg` and the lookups `gethostbyname`, `gethostbyname_ex`, `gethostbyaddr` and
   `getnameinfo` went around it: a datagram or a DNS query could carry data out. They are
   blocked now. Unix sockets still work.
4. **A data folder others could write to was used** (low). Another user could put their
   own token file there. Such a folder, or one owned by another user, is now refused.
   macOS creates the folder privately, so the test makes the unsafe folder itself.

### Placed in later steps

5. **Analysis files hold the originals unencrypted** (medium). `analyze --output` writes
   detections with their values, mode 0600, for review in the CLI. Such a file is a
   mapping in all but name. Step 2 stores it encrypted or drops it. *Fixed in step 2:*
   the file is sealed with the storage key ([ADR 0022](0022-reversible-mappings.md)).
6. **Native code is outside the network guard**: the guard covers Python's `socket`
   module. The Rust tokenizer, ONNX Runtime, MuPDF and other programs are covered only
   for Tesseract, by its macOS sandbox. Step 4 checks the whole process with the
   operating system's sandbox. *Fixed in step 4:* the desktop application runs the engine in
   macOS's sandbox, with loopback listening only and the name resolver closed.
   `scripts/verify_offline.sh` checks the walls and the whole workflow
   ([ADR 0024](0024-offline-checked-by-the-os.md)).
7. **Hostile documents.** There are already limits: 10,000 ZIP entries, part and total
   sizes and compression ratio; no DOCTYPE; 5,000 PDF pages; image pixels. Missing:
   - a time limit per document;
   - bounds on a PDF stream's decompressed size;
   - a fuzz test.

   That is step 3. *Fixed in step 3:* a probe in a child process with limits on time
   and memory, image sizes checked before decoding, quadratic detection removed, a
   detection time limit, and a fuzzer ([ADR 0023](0023-hostile-documents.md)).
8. **The application starts the engine from the project's virtual environment**
   (`PRIVACY_ENGINE_PROJECT` can point elsewhere). Only the same user can change it,
   which is out of scope. The packaged sidecar replaces it in step 7. *Fixed in step 7:*
   a built application runs its own packaged engine from its resources, with `-I`, and
   never looks for another Python ([ADR 0027](0027-packaging.md)).

9. **Text in hidden layers of a PDF was not read** (high; found 2026-12-28, there since
   Phase 2). It stayed in the export, and the warning said that it had been checked.
   *Fixed in engine 0.1.8* ([ADR 0033](0033-qr-codes.md)).

10. **An SVG picture kept what was removed from its PNG copy** (medium; found 2026-12-28,
   there since images are read). Word keeps both and shows the SVG, so a value hidden in
   the PNG could still be seen. An SVG was not reported as not inspected either. *Fixed in
   engine 0.1.9* ([ADR 0033](0033-qr-codes.md)).

The library that reads QR codes, added in 0.1.8, is native code on untrusted pictures: it
runs only in a child process with limits (the same record).

The window in a browser (`privacy-engine web`, 2027) adds ways in, and a browser's extensions,
which nothing here can stop: [ADR 0043](0043-window-in-a-browser.md) lists them.

The audit of what steps 5 to 7 added (the SDKs, the model pack, the packaged engine) is
in `docs/security/mvp-security-report.md`.

### Accepted

* Outputs are written 0644, like any document the user saves, in a folder the user
  chose.
* Values in the engine's memory can be paged out; macOS encrypts swap.
* A path can be swapped between the check and the open by a program of the same user
  (Phase 3).

### Checked and kept

* The socket is bound to 127.0.0.1 before uvicorn sees it.
* The guard checks Host and Origin, serves CORS only for the application, compares the
  token in constant time and limits body size.
* Path policy: no hidden folders, no data folder, no `~/Library`, links resolved first.
* Telemetry and interactive docs are off.
* The application's CSP and capabilities: connections go only to the engine, the only
  plugin is the file dialog, and the prototype is frozen.
* Tesseract reads stdin and writes stdout in a sandbox without network or writes.
* Outputs are written atomically, next to their target.
* Model files are checked against their SHA-256 manifests, and `uv.lock` pins every
  package's hash.

## Consequences

* The SDKs (steps 5 and 6) do the handshake before their first request and read the
  token again after a 401.
* A client that does not do the handshake still works (the token is enough). The
  handshake protects only the clients that use it.
* Every later step is reviewed against this model, and the model is updated when a step
  changes what is protected.
