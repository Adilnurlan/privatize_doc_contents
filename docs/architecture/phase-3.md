# Phase 3: desktop application

Status: steps 1 (the core of the local API) and 2 (the Tauri scaffold) built,
2026-12-23. Steps 3 to 6 to do.

Plan approved by the project owner on 2026-12-23:

1. **Core of the local API** (ADR 0011) (built): below.
2. Tauri 2 scaffold (built): React, strict TypeScript, Vite, MUI Joy, React Query; the
   application starts the engine from the project and shows its offline status.
3. Upload: drag and drop, analysis with progress.
4. Review: a text preview with detections highlighted, categories, confidence, approve,
   reject, add a value, change a replacement; model suggestions shown apart.
5. Settings, export with verification, the report.
6. Playwright tests of the web front end against the real local API (Playwright cannot
   drive the Tauri window on macOS).

Decisions of the plan: no history of recent documents for now (file names can be
personal data); review endpoints are part of the API, so the application has no second
route to the engine; the preview is the document's text from the IR for every format,
page images of PDFs later.

## Step 1: the core of the local API (as built)

| Module | Responsibility |
|---|---|
| `engine/api/security.py` | the token file, the request guard (Host, Origin, CORS, body size, bearer token), the path policy |
| `engine/api/service.py` | documents in memory, jobs on one worker thread, analyze / export / process |
| `engine/api/app.py` | routes, error handlers, FastAPI telemetry off |
| `engine/api/schemas.py` | request and response bodies |
| `engine/api/server.py` | binding 127.0.0.1, uvicorn without logging setup or access log |
| `engine/paths.py` | the application data folder (models, token) |

`privacy-engine serve [--port 8765] [--allow-dir DIR]... [--allow-origin ORIGIN]...`

### Endpoints (`/api/v1`)

| Method and path | What |
|---|---|
| `GET /health` | status, version, offline, formats, entity types |
| `POST /analyze` `{path, entities?, threshold?, allow_degraded?}` | 202, a job and a new document |
| `GET /jobs/{id}` | status (queued, running, succeeded, failed), stage, error code, verified, written |
| `GET /documents/{id}` | name, status, format, size, counts by type, pending, suggestions, warnings |
| `GET /documents/{id}/entities` | detections with their values, for review (`no-store`) |
| `GET /documents/{id}/blocks` | the document's text blocks, for the preview (`no-store`) |
| `POST /documents/{id}/decisions` | approve / reject / back to pending, one occurrence or every one, a replacement |
| `POST /documents/{id}/manual` `{value, entity_type}` | a value the detection missed, everywhere |
| `POST /redact` `{document_id, output_path, mode, pending, allow_unsupported, overwrite}` | 202, export with verification |
| `POST /process` `{path, output_path, …}` | 202, analyze and export without review |
| `GET /documents/{id}/report` | the document report (ADR 0010): counts, no values |
| `DELETE /documents/{id}` | forget a document |

The decisions and manual endpoints are additions to the list in CLAUDE.md: the review
screen needs them, and going around the API would make a second route to the engine.

### Security

* **Loopback only.** The socket is bound to 127.0.0.1 by the engine before uvicorn sees
  it; there is no option for another address. The network guard stays on.
* **Token.** `api-token` in the application data folder (`PRIVACY_ENGINE_HOME`, or
  `~/Library/Application Support/privacy-engine` on macOS): 43 random URL-safe
  characters, mode 0600, created without following links; a file others can read, a
  link, or a file of another user is refused. `Authorization: Bearer <token>` on every
  request, unknown paths included, compared in constant time; never from the query.
* **Host and Origin.** Only `127.0.0.1:<port>` and `localhost:<port>` are served (DNS
  rebinding: a page that points its own name at 127.0.0.1 still sends its name). A
  request with an `Origin` is served only for the Tauri origins and those given with
  `--allow-origin`, which must themselves be local (`http://localhost:1420`). CORS
  preflights from those origins are answered without the token, as browsers send them;
  the real request still needs it.
* **Paths.** Absolute paths only, resolved through links before the check; allowed only
  inside the allowed folders (default: the home folder), never in a hidden folder, the
  application data folder or `~/Library`. Inputs must be regular readable files.
  Outputs go into an existing allowed folder, never over the source, over an existing
  file only with `overwrite`, never through a link. A race between the check and the
  open by another process of the same user is not defended against: that user can read
  the files anyway.
* **Bodies.** JSON up to 1 MiB; documents are read from disk, never uploaded.
* **No values out.** Error responses are a code and a fixed message: no path, no
  value; validation errors list fields and messages, never the input. Logs carry ids,
  stages and exception types only; uvicorn's access log is off. FastAPI's telemetry is
  off (ADR 0013). No interactive docs (they load scripts from a CDN); the OpenAPI schema
  is served behind the token.
* **Memory only.** Documents, analyses and reports live in the server's memory; at
  most 16 documents, the oldest idle one dropped first. Nothing is written but the
  outputs asked for. Responses with document content are `Cache-Control: no-store`.

### Jobs

One worker thread runs jobs in order: the models are large and not made for concurrent
use. The analyzer of the last configuration is kept; another configuration releases it.
An export works on a copy of the analysis, so decisions sent meanwhile do not change it
halfway; a document cannot be changed while it is exported. A failed verification
writes nothing (`verification_failed`); `pending: fail` with unreviewed detections is
`pending_review`.

### Tests

`tests/api/test_api.py`: analyze, review, manual value, export and report; pending
policy; process; chosen types; unreadable documents; overwrite; unknown ids; removal;
validation errors without their input; the document limit. `tests/security/
test_api_security.py`: every route without a valid token, the token not from the query,
other hosts and origins, CORS for the application, only local origins allowed, large
bodies, paths outside the folders, hidden and denied folders, links, outputs, errors
without paths or values, a whole workflow without a value or file name in the logs, the
token file's mode and refusals, telemetry off, and a real server on loopback.

Checked by hand on 2026-12-23: `privacy-engine serve` in its own process with the
network guard on, driven with curl (401 without the token, 400 for another Host, 403
for another Origin and for `/etc/passwd`, analyze and redact of an invented text with
the full models, verification passed); `lsof` showed the only listening socket on
127.0.0.1; the log held only the start line.

### Not yet (step 1)

* SDKs (Python, then TypeScript), encrypted mapping storage, security testing of the
  packaged application: Phase 5 (ADR 0011).
* Cancelling a running job; progress within a stage.
* Jobs and documents do not survive a restart of the server, by design for now.

## Step 2: the Tauri scaffold (as built)

`apps/desktop`: Tauri 2, React 19, strict TypeScript, Vite, MUI Joy, React Query.

| File | Responsibility |
|---|---|
| `src-tauri/src/engine.rs` | finding, starting and stopping the engine; reading the token |
| `src-tauri/src/lib.rs` | the commands `engine_connection` and `engine_exit_code`; stopping the engine on exit |
| `src-tauri/tauri.conf.json` | the window, the content security policy |
| `src/api/client.ts` | calls to the API with the token; API errors |
| `src/api/engine.ts` | the engine's state (starting, ready, stopped, unavailable), polled |
| `src/components/` | the status in the header (engine, offline), the first screen |
| `src/strings.ts` | the interface text, in Russian for now |

* **Starting the engine.** The application runs `.venv/bin/privacy-engine serve --port
  8765 --exit-with-stdin` of the project (`PRIVACY_ENGINE_PROJECT`, or the repository the
  application was built in), plus `--allow-origin http://localhost:1420` in debug builds
  for the Vite server. It runs the virtual environment's entry point, not `uv run`: `uv
  run` may sync packages over the network on start, and killing `uv` may leave the
  engine running. The engine is a direct child; its standard input is a pipe the
  application holds. On exit the application closes it, and the engine stops by itself
  (`--exit-with-stdin`), also when the application crashed; after five seconds it is
  killed. If the port is taken by an engine started by hand, the child exits and the
  window uses that engine, which has the same token.
* **The token.** The engine creates it; the application reads it from the engine's data
  folder (the same rule as `engine/paths.py`), refusing a file others can read, and
  gives it to its own window through a command. The window calls the API directly.
* **Content security policy.** `connect-src` allows only the application itself, its
  IPC, and `http://127.0.0.1:8765`; scripts only from the application; no frames,
  objects or forms; inline styles for Emotion. Development adds the Vite websocket and
  inline scripts (React refresh). System fonts only; nothing is loaded from the network.
  The window's only capability is `core:default`; the template's opener plugin was
  removed (it opens URLs and files outside the application).
* **Offline status.** The header shows the engine's state and the API's `offline` flag
  (the network guard of the engine's process is on); "not confirmed" when it is off.

### Tests

`cargo test` (the engine's arguments, the virtual environment's entry point, the
repository as the project, refused token files), `npm run typecheck`, `npm run build`;
`tests/security/test_api_security.py` checks that the engine stops when its stdin
closes. Playwright comes with step 6.

## Step 3: upload and analysis (as built)

| File | Responsibility |
|---|---|
| `src/components/DropZone.tsx` | files dropped on the window, or chosen in the system dialog |
| `src/components/DocumentCard.tsx` | one document: the stage of its analysis, then what was found |
| `src/api/documents.ts` | `POST /analyze`, the job polled every 500 ms, the document, `DELETE` |
| `src/App.tsx` | this session's list of documents |

* **Paths, not files.** Tauri's drag-and-drop event and the dialog give the window
  absolute paths; the window sends them to `POST /analyze` and never reads a file. What
  may be read is decided by the engine's path policy: files in the home folder, outside
  hidden and system folders (`path_not_allowed` otherwise, shown in Russian).
* **The dialog plugin.** `tauri-plugin-dialog` is the one plugin; the window's
  capabilities are `core:default` and `dialog:allow-open` (no saving, no messages, no
  file system access). The plugin pulls in `tauri-plugin-fs` as a library to remember
  chosen paths; its commands are not granted to the window. The dialog filters PDF, DOCX,
  XLSX, CSV and TXT; a dropped file of any kind goes to the engine, which recognizes the
  format by content and refuses what it cannot read.
* **No history.** The list lives in the window's memory and is gone when the application
  closes (a Phase 3 decision); the engine keeps documents in memory too, at most 16, and
  may forget an idle one; the card then says so (`document_not_found`). "Remove" forgets
  the document in the engine as well; it is offered once the analysis has finished,
  because an analysis cannot be cancelled yet.
* **Progress.** The stage the job reports (in the queue, reading, loading models,
  detecting) under an indeterminate bar: the engine gives no percentage, and the window
  does not invent one. Jobs run one at a time, so several files wait in the queue.
* **The summary.** Counts by category (suggestions included), how many wait for review,
  the warnings with a mark when content cannot be inspected; "nothing found" says that
  this does not mean the document holds nothing sensitive. The review button waits for
  step 4.

Checked by hand with the application's own engine and invented content: a text file
went through the stages to `ready` with its counts; a damaged PDF failed with
`unreadable_document`; a folder, a missing file and a file outside the home folder were
refused (`not_a_file`, `file_not_found`, `path_not_allowed`); a removed document is gone
(404). The window itself is checked by Playwright in step 6.

### Not yet (step 3)

* Engine warnings are shown with the engine's own (English) text.
* No cancellation of an analysis; no choice of categories before it (settings, step 5).
