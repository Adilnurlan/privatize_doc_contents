# 0024. Offline behaviour checked by the operating system: the engine in macOS's sandbox

Status: accepted, 2026-12-24 (Phase 5, step 4).

## Context

The engine must never use the network while it processes documents. Until this step
the evidence was the engine's own:

* an in-process guard (`engine/offline.py`) that replaces Python's `socket` connection,
  datagram and name lookup functions;
* `pytest-socket` in the test suite.

Both live in Python. Finding 6 of the threat model ([ADR 0021](0021-threat-model.md)):
native code bypasses them. The Rust tokenizer, ONNX Runtime, MuPDF, spaCy's compiled
parts and the C library's resolver call the kernel directly. Only Tesseract ran in a
sandbox.

Checked before deciding:

* **The workflow runs with the network denied by the kernel.** `sandbox-exec` with
  `(deny network*)`, loopback listening and inbound allowed, runs the local API with
  every model: analysis, export and verification. `lsof` showed only the listening
  socket.
* **The name resolver was a hole.** Allowing outbound Unix sockets let DNS through:
  the C library asks `mDNSResponder` over a Unix socket and its Mach service
  (`com.apple.dnssd.service`), and that daemon sends the query. Without that rule, and
  with the Mach service denied, a lookup fails.
* **The kernel answers at once.** Connections and datagrams are refused with `EPERM`
  before a packet is built. The resolver's Mach service is refused with
  `BOOTSTRAP_NOT_PRIVILEGED`. So every check can be made without sending anything that
  could reach another computer.
* **Nothing tries.** An audit hook that recorded every socket, lookup and HTTP event
  saw no outbound event and no refusal by the guard:
  - the 20 corpus documents in every format, images and a scanned PDF through OCR;
  - every model loaded.

  The one event was urllib3 binding a socket to `::1`, at import, to learn whether IPv6
  works.
* **A process can learn that it is sandboxed.** `sandbox_check(getpid(),
  "network-outbound", 0)` returns 1 when outbound network is denied.
* **Runtime packages with network code.** 30 of the 85 packages the engine runs on
  carry network code. Examples:
  - `requests` and `tldextract`, through Presidio and spaCy;
  - `httpx` and `huggingface_hub`, through tokenizers;
  - `httpx2`, through weasel;
  - `hf_xet`, a native library that imports `connect`;
  - `uvicorn`, the local API.

## Decision

### The engine runs in the kernel's sandbox

`engine/sandbox.py` gets a second profile, `ENGINE_PROFILE`:

```
(version 1)(allow default)(deny network*)
(allow network-bind (local ip "localhost:*"))
(allow network-inbound (local ip "localhost:*"))
(deny mach-lookup (global-name "com.apple.dnssd.service"))
```

What the profile allows and denies:

* The engine may listen and answer on loopback: the local API.
* Every other network operation is denied, connecting to loopback too, so a proxy on
  the computer cannot relay for it.
* So is the resolver's Mach service.
* Files stay writable: outputs, the mapping store, temporary files.

The desktop application always starts the engine as
`/usr/bin/sandbox-exec -p ENGINE_PROFILE privacy-engine serve …` on macOS, when the
launcher exists (`apps/desktop/src-tauri/src/engine.rs`). The window reaches it from
outside, over loopback, as before. The two copies of the profile are compared by a
test.

A sandboxed process cannot start another sandbox. So, inside the engine's sandbox:

* Tesseract and the probe ([ADR 0023](0023-hostile-documents.md)) run in the engine's
  sandbox, which also denies them the network;
* the probe then loses only its own ban on file writes;
* Tesseract's name in reports says "in the engine's sandbox".

The CLI is not re-executed into the sandbox: a program that restarts itself is harder
to reason about, and the guard still applies. The README gives the command for those
who want the kernel's wall for the CLI too.

### What the engine says about the network

* The guard counts what it refuses, by kind only (connect, datagram, lookup). It keeps
  no address, host or port.
* `GET /health` gains two fields:
  - `network_attempts`: the counts since start;
  - `sandboxed`: whether the kernel denies the process outbound network.
* `privacy-engine doctor` prints both.
* The window's offline indicator:
  - stays green only when the guard is on and nothing was refused;
  - its tooltip says whether the kernel's sandbox is the second wall;
  - a refused attempt turns it into a warning with the count.

### `scripts/verify_offline.sh`

The check runs on demand (`--quick`: one document per format). The engine runs in
`ENGINE_PROFILE`, and the script plays the window's part from outside:

1. **The walls** (`engine/evaluation/network_walls.py`), inside the sandbox. Each must
   be refused by the kernel:
   - TCP to documentation addresses (RFC 5737, RFC 3849), over IPv4 and IPv6;
   - a UDP datagram;
   - the resolver's Unix socket and its Mach service;
   - a connection to loopback;
   - TCP from a child process.

   Listening on loopback must work. A name needing DNS is never looked up: if the
   resolver were open, the query would leave. Outside a sandbox the checks are not run.
2. **The workflow without the guard.** With an audit hook recording every socket,
   lookup and HTTP event, in the sandbox, it runs:
   - every corpus document in every format, images and a scanned PDF through OCR, with
     all models;
   - then the CLI's doctor, analyze, anonymize, process with a saved mapping, restore
     and mappings list, with the guard on.

   No outbound event and no bind other than loopback may be recorded, and the guard
   must refuse nothing.
3. **The local API**, started as the application starts it, called over loopback:
   - every document analyzed, read, redacted and reported;
   - a process with a saved mapping, a restore, the mappings.

   `/health` must say `sandboxed` and report no refused attempt.
4. **`lsof`**, 0.2 s between samples, over the engine and all its children: only
   the API's listening socket and loopback connections to it.
5. **The packages.** Every runtime package with network code is on the reviewed list.
   Those the list marks `imported = false` were not loaded.

The report is Markdown, on standard output or in `--report FILE`. Reports are not
committed yet: step 8 collects the release's.

### The packages with network code, reviewed

`engine/evaluation/network_audit.py` walks the installed closure of the
`privacy-engine` distribution through `importlib.metadata`. It leaves out extras and
the development group. It finds:

* Python files that import a network module;
* native libraries that import a network function, read with `nm -u`.

`docs/security/network-code.toml` names each package with what was found and the
reason it cannot reach the network while the engine runs. A test fails when:

* a package, module or function is found that the list does not name;
* the list names one that is gone.

An upgrade that brings network code must therefore be reviewed. Examples:

* `tldextract` would fetch the public suffix list, but only Presidio's EmailRecognizer
  calls it. The engine builds its registry without Presidio's predefined recognizers
  and has its own email recognizer.
* `huggingface_hub` and `hf_xet` are not loaded: tokenizers read their files with
  `Tokenizer.from_file`.

## Consequences

* The application's engine is behind two walls: the guard in Python and the kernel.
  Native code included, it cannot connect anywhere but loopback inbound, nor resolve a
  name through the system. Finding 6 of ADR 0021 is fixed for the application. For the
  CLI, the README gives the sandboxed command.
* The sandbox is macOS's. `sandbox-exec` is deprecated as a command but is what the
  system's own services use. If it goes away, the launch falls back to the engine
  alone. Then `/health` says `sandboxed: false` and the window's tooltip says so.
  Windows and Linux have no such wall yet; step 7 looks at packaging there.
* What the checks show is about the runs they make: evidence, not proof that no input
  could make the engine try. That is what the sandbox is for. The audit list and the
  import checks narrow what would have to go wrong.
* `lsof` samples. A connection opened and closed between two samples (each takes about
  half a second) is missed; the audit hook and the kernel's refusal do not depend on
  timing.
* The package scan reads imports, not behaviour. An import built at run time, or a
  native library that finds a function by name, is invisible to it. The sandbox stays
  the wall for those.
* `verify_offline.sh` takes minutes with every model. It is run before a release (step
  7 runs it on the built application), not in the test suite. The suite runs the walls
  and a short sandboxed API run on macOS.
