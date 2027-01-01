# Phase 3: desktop application

Status: built, 2026-12-23: the local API, the Tauri scaffold, upload, review, settings,
export and the report, with end-to-end tests (steps 1 to 6).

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
| `GET /documents/{id}/layout` | page sizes, and where each detection is on them (ADR 0028, `no-store`) |
| `GET /documents/{id}/formatting` | how the text of a DOCX or XLSX looks, and the pictures in it (ADR 0032, `no-store`) |
| `GET /documents/{id}/pictures/{n}?width=&after=` | a picture in the text, before or after, as for pages (ADR 0032, `no-store`) |
| `GET /documents/{id}/pages/{n}?width=&after=` | a picture of a page, as it is or, with `after=placeholder` or `blackout`, as the export would leave it (ADR 0029, `no-store`) |
| `POST /documents/{id}/places` | where pieces of the text are on the pages, asked by block and offsets (ADR 0039, `no-store`) |
| `GET`, `POST /documents/{id}/areas` | areas of pages painted over by hand; POST replaces the whole list |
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
  link, or a file of another user is refused. (Since Phase 5, step 1: a new token at
  each start, and the server proves it holds it with `GET /handshake`; ADR 0021.) `Authorization: Bearer <token>` on every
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
| `src/api/client.ts` | calls to the API with the token; API errors (since Phase 5: through the TypeScript SDK, [ADR 0026](../adr/0026-typescript-sdk.md)) |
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
  (the network guard of the engine's process is on); "not confirmed" when it is off. Since
  Phase 5 it is a warning also when the guard refused an attempt, and its tooltip says
  whether the kernel's sandbox is on ([ADR 0024](../adr/0024-offline-checked-by-the-os.md)).
* **Theme.** Light until the person switches with the button in the header, whatever the
  system's theme; the choice stays in the window's storage. The frame follows it, which
  takes one more window permission, `core:window:allow-set-theme` (added in 0.1.1).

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

## Step 4: the review screen (as rebuilt for 0.2.0)

The first version listed every detection. An invented contract of 70 pages gave 912 rows
for 21 values, and nothing said that what was found is replaced anyway. A person now
decides on values and reads the document before and after.

| File | Responsibility |
|---|---|
| `src/components/review/ReviewScreen.tsx` | the screen: decisions, their undo, the message about them |
| `src/components/review/ValueList.tsx` | the values, by category; what a person should look at; search and add |
| `src/components/review/ValueDetails.tsx` | the selected value: replacement, spellings, how it was found |
| `src/components/review/BeforeAfter.tsx` | the text before and after, pages, occurrences, marking by hand |
| `src/components/review/BlockRow.tsx` | one block before and after, its caption and highlights |
| `src/components/review/TableRows.tsx` | rows of a table, before and after level with each other |
| `src/components/review/Lazy.tsx` | draws a chunk when it is near the view, keeps the place while scrolling |
| `src/components/review/PageView.tsx` | the real pages (PDF, images), before and after: highlights, painting over areas |
| `src/components/review/TextPicture.tsx` | a picture in the text of a DOCX, before and after |
| `src/components/review/settle.ts` | keeps a place in view while what is around it is drawn |
| `src/components/review/Thumbnails.tsx` | every page, small, beside the pages: pictures of a PDF, sketches of a DOCX |
| `src/components/review/toolbar.tsx` | what both views share: occurrences, the page number, pages seen |
| `src/review/search.ts` | the search in the document (ADR 0039), tested the same way |
| `src/review/layout.ts` | blocks into pages, sheets, tables and chunks, tested the same way |
| `src/review/look.ts` | how the text looks: pictures between blocks, bold and the like, tested the same way |
| `src/review/sketch.ts` | a page of a DOCX drawn very small, tested the same way |
| `src/review/areas.ts` | drawing, moving and resizing areas, tested the same way |
| `src/review/model.ts` | the logic, tested with `npm test` (Node's own runner) |
| `src/api/review.ts` | `entities`, `blocks`, `decisions`, `manual`, `layout`, `pages`, `areas` |

* **Values, not detections.** One row for all detections that share a placeholder, so the
  spellings the engine joins ("Петра Примерова") are one row too. Its switch decides every
  occurrence; "Оставить здесь" decides the one on screen.
* **What the switch shows** is what the export would do now: found values are hidden,
  suggestions (ADR 0012) are not, until someone decides otherwise.
* **"Посмотрите сами"** holds the undecided values that are a suggestion, overlap another
  category, or have no detection of confidence 0.6 or more. It offers "Скрыть все" but not
  "Оставить все": one click should not let all doubtful values through.
* **Undo.** The message about a decision puts back the status each detection had. Marking
  by hand has no undo: it may have replaced a detection inside it, and rejecting it would
  let that one through.
* **Reviewed by a person** is said by "Подтвердить", not by looking: until then the report
  says the values were replaced without review, and "Не экспортировать" refuses.
* **Before and after** are the document's text (IR blocks), paragraph against paragraph,
  with captions where a block is not plain text; not a rendering of the file. "После" is
  a preview made in the window by the engine's rules (`afterPieces`: overlapping values
  become one replacement); the file itself is checked at export. "Метки / Закрасить" is
  the setting "Чем заменять", so the export starts from what was shown.
* **Tables (since 0.6.0)** of DOCX, XLSX and CSV stand as tables, merged cells included,
  each row level before and after (ADR 0030). Sheets have their letters and numbers, a
  hidden sheet says so. A long table keeps its first row in view; a wide one scrolls
  sideways on both sides at once.
* **Pages of a Word file (since 0.7.0)** come from the marks Word leaves in it, and are
  called approximate everywhere (ADR 0031). They are turned and shown small like those of
  a PDF. A file without marks has none.
* **The look of the text (since 0.8.0)**: headings, list numbers, bold text, alignment and
  pictures of a DOCX, bold text and alignment of a workbook's cells (ADR 0032). A picture
  "После" is the one the export would write.
* **"Страница" (since 0.3.0)** shows a PDF or an image file as it is, and opens first for
  them; "Текст" is the view before and after. What will be hidden is highlighted, a click
  chooses the value in the list. A drag paints an area over: it can be moved, resized by
  its corners, spread to every page, removed; arrows, Delete and "Отменить" work too. The
  area is dark but not solid on the screen, so that one sees what it covers; in the file
  the place is black and empty (ADR 0028).
* **"Рядом / До / После" for pages (since 0.4.0).** "После" is the page as the export would
  leave it, drawn by the engine with the export's own code (ADR 0029), so placeholders have
  their real size and place. It is drawn again after each change of the review, once the
  engine has the change; until then the older picture stays, marked "обновляется…". A window
  1320 pixels wide or more (1400 in 0.4.0) opens with both pages, a narrower one with "До". The same clicks
  and drags work on either page; the corners and the menu of an area are on "До" when both
  are shown. It is still a preview: only the export checks the file.
* **Turning pages (since 0.4.0).** "‹ ›" beside the page number, in both views, and the
  keys ← →. While a painted area is chosen the keys move it; "Esc" lets go of it.
* **"Миниатюры" (since 0.5.0).** Beside the pages of a document of four or more, every page
  small: orange where something will be hidden, black where it was painted over, a tick for
  a page that was on screen (its number is bold until then), a frame for the one on screen.
  A click leads to it. The pictures are of the pages as they are, so a decision redraws
  only the marks; only those near the view are asked for, one after another, so the page
  being looked at waits for one of them at most (4 ms for a page of text, 71 ms for a
  colour scan of 300 dpi, measured on synthetic pages).
* **The menu is in the header (since 0.5.0)**, not in a column: the review needs the width.
  The least width of the window is 1000 pixels, where the header fits in one row.
* **Line ends of a PDF** inside a paragraph are shown as spaces, one for one, so offsets
  hold; a line clearly shorter than the block's longest keeps its end.
* **Offsets.** The engine counts code points; the window converts them to UTF-16
  indexes, so marks after an emoji or another character outside the BMP stay on their
  text.
* **Missed values.** Text selected in either column, or typed into the search, is hidden
  everywhere: whole words, whatever the whitespace between them. The engine says how many
  places it marked. Until 0.2.0 it compared the whitespace too and missed a name broken
  over two lines of a PDF (3 of 12 places in a test document).
* **"Другое" (`OTHER`, since 0.2.1)** hides any text by hand, up to 5000 characters: a
  clause, a price, a project's name. It is not among the categories to look for, since
  there is nothing to look for; the settings say where it is. It is found in any case
  ("Срок", "срок"), as export verification reads it. The detections inside it stay: when
  the text is kept after all, the names in it are still hidden. A selection longer than
  60 characters is offered as "Другое" at once.
* **Replacements.** A value keeps one replacement: a new one is sent for every detection
  of it. A replacement holding the value, or a word of it of four or more letters or
  digits ("[Айгерим]" for "Айгерим Тестова"), is refused before it is sent; export
  verification would refuse the value itself anyway.
* **Never complete.** The screen says that automatic detection may miss data, and counts
  the pages that have been on screen, so that a short list does not look like a finished
  review. The count is of page numbers, kept in memory only.
* **Large documents.** A block redraws only when its detections change. The contract of 70
  pages (420 blocks, 912 detections) opens in 0.4 s; a decision on 54 places takes 0.3 s.
  Since 0.6.0 only what is near the view is drawn (of 3000 rows, about 1100 cells), and
  the whole document is shown from the start; past 1500 blocks "Только фрагменты с
  находками" can filter it.

Tests: `src/review/*.test.ts`, `e2e/review.spec.ts` (14, one
on a PDF of twelve pages), `e2e/tables.spec.ts` (4), `e2e/word-pages.spec.ts` (3),
`e2e/word-look.spec.ts` (3),
`tests/documents/test_other_text.py` (a whole clause, in every format).

### Not yet (step 4)

* No hints where to look (pages with pictures, badly read text): planned next.
* DOCX and XLSX do not look just as in Word and Excel, which alone know their layout.
* Nothing can be painted over by hand in the pictures of a DOCX.
* No keyboard shortcuts.
* Marking by hand does not find a value spread over two blocks (over a page break, say).
  A selection over several paragraphs is not hidden; the window says to hide them one by
  one. Marked everywhere in parts, a short part ("1.") would vanish from all the document.

## Step 5: settings, export and the report (as built)

| File | Responsibility |
|---|---|
| `src/components/settings/SettingsScreen.tsx` | categories, replacement mode, unreviewed detections |
| `src/components/export/ExportScreen.tsx` | export options, where to save, the export job |
| `src/components/export/ReportView.tsx` | the engine's report of the last export |
| `src/settings.ts` | settings in the window's local storage, checked when read |
| `src/warnings.ts` | every engine warning in Russian, from its code, count and pages |
| `src/paths.ts` | file names; the suggested output next to the source |

* **Settings** are preferences only: the categories to look for (the engine's defaults
  until changed; at least one; since 2026-12-29 the list also says what there was to choose
  from, so a category that comes with an update is on, and one turned off stays off), the
  replacement mode (placeholders or blackout) and what
  to do with unreviewed detections (replace them, or refuse the export). They are kept in
  the window's local storage, so they survive a restart; no document, value or file
  name is. Categories apply to documents added afterwards. The screen also says what is
  stored (only the token and these settings; documents live in the engine's memory),
  which languages are detected and how (per sentence, by script; Kazakh in Latin letters
  was taken for English until Phase 4, step 4), and that custom dictionaries and rules are not available yet.
* **Export.** The options start from the settings and can be changed for one export.
  The output is chosen in the system's save dialog (the window's second and last dialog
  permission, `dialog:allow-save`), suggested as `name.anonymized.ext` next to the
  source, like the command line. The dialog asks before replacing a file, so the window
  sends `overwrite: true`; the engine still refuses the source itself and paths outside
  its policy. The export button stays disabled while unreviewed detections would refuse
  it, and while content that cannot be inspected is present and not explicitly allowed.
  The job's stages (anonymizing, verifying, writing) are shown; a file is written only
  when verification passed, and the success message says that this proves only that
  the replaced values are gone.
* **The report** is the engine's (counts and codes only): the verdict (passed, failed
  with what remained or what a fresh scan found unreviewed, or refused before
  verification), how much a person reviewed, what was replaced, what was inspected,
  and the warnings grouped by what they ask of the user: not inspected, limited, worth
  a look, changed by the export. It ends with the engine's statement, in Russian. A
  decision made after an export makes the report stale; the engine drops it and the
  screen hides it.
* **Warnings in Russian.** `ProcessingWarning` and the report's warnings gained two
  optional fields, `count` and `pages`: the numbers a message interpolates, so that a
  client can word a warning in its own language without parsing English. A test checks
  that every warning whose message interpolates a number also gives it there, and
  another that the desktop application has a text for every warning code. The fields
  are additive; the report's schema version is unchanged.

Checked in Chrome against a separate engine with invented documents: a category
turned off in the settings is not looked for; a text file exported with every found
value replaced (read back from the written file) and the report shown; a decision after
the export hid the stale report; refusing unreviewed detections disabled the export; a
PDF with a scanned page needed the explicit allowance, was exported with its text
removed, and its report listed the scanned page under "not inspected". No console
errors; the engine's log holds only its start line.

### Not yet (step 5)

* The report is shown, not saved to a file (the window cannot write files; the command
  line's `--report` can).
* No "show in Finder" (the opener plugin was left out on purpose).
* Reversible mappings and their encrypted storage are Phase 5.

## Step 6: end-to-end tests (as built)

`npm run e2e` in `apps/desktop` (Playwright, `@playwright/test`).

* **What runs.** Playwright cannot drive the Tauri window on macOS, so the tests open
  the same interface from the Vite server in the installed Chrome (no browser is
  downloaded; `E2E_BROWSER_CHANNEL` picks another). The engine is the real one, started
  as the application starts it, but on port 8799 with its own data folder and with
  `--allow-dir` for the test folders only, so a running application and the user's
  token are left alone; Vite runs on 1421. The installed models are used (the engine's
  own `models_dir()`); the tests need them, like the application.
* **The bridge.** `e2e/fixtures.ts` stands in for the Rust side: the engine's address
  and token, its exit code, the event plugin (file drops are sent as Tauri sends them)
  and the open and save dialogs. Any other command fails the test, so a new one the
  window starts using cannot go unnoticed.
* **Documents** are invented, written before the run into a fixed folder under the
  system's temporary folder: a contract in text, a damaged PDF, a folder named like a
  file, a file outside the allowed folders, and a PDF with a scanned page from the
  engine's own test builder.
* **Every test** also checks that the window made no request outside this computer
  (only its own server and the engine) and that no error reached the page.
* **Covered.** Offline status; choosing and dropping files; errors in Russian (damaged,
  folder, missing, outside the allowed folders); removal from the list and the engine;
  marks in the text (also after an emoji); approve for every occurrence and the next
  one selected; reject and undo; a leaking replacement refused and a new one given to
  every occurrence; text selected in the document marked by hand, and a value not in
  the text; the suggestions tab; export with the written file read back (no value
  left, a suggestion kept); blackout; the source never overwritten; the export refused
  while detections are unreviewed; a stale report hidden; the scanned PDF exported only
  with the allowance, its report listing the page as not inspected; a category turned
  off not looked for; settings kept across a reload and reset; the export starting from
  the settings. 20 tests, about 30 seconds.
* **Checked that they can fail:** with the export no longer blocked by content that
  cannot be inspected, the scanned-PDF test failed; with a request to an outside
  address added to the window, the network check failed.

**A fix found by running them twice.** The engine's listening socket had no
`SO_REUSEADDR`, so the connections it had closed, lingering in TIME_WAIT, kept a
restarted engine from its port for about half a minute: running the tests again, and
equally closing and opening the application, failed with "address already in use".
`bind()` now sets `SO_REUSEADDR` (on Windows `SO_EXCLUSIVEADDRUSE` instead, where
`SO_REUSEADDR` would let another program take the port). A second server on the port
is still refused; both are tested.

## The window in a browser (as built, 2027-01-01)

`privacy-engine web` ([ADR 0043](../adr/0043-window-in-a-browser.md)): the same interface in a
browser on this computer, without Tauri and Rust.

| Module | Responsibility |
|---|---|
| `engine/cli/web.py` | the command: starts the engine as a child, makes the codes, opens the browser |
| `engine/api/web.py` | the page's files, its policy, `POST /enter` (a code for the token) |
| `engine/api/server.py` | `serve_web`: the API without paths, the page in front of it, codes from standard input |
| `apps/desktop/src/platform.ts` | `inBrowser`, set by `npm run build:web` |
| `apps/desktop/src/api/entry.ts` | the code out of the address, the token in the tab's storage |
| `apps/desktop/src/api/browser.ts` | a file sent, the output fetched |

In place of `/analyze`, `/process` and `/redact` this engine has:

| Method and path | What |
|---|---|
| `POST /upload`, the file as the body, `X-Document`: percent-encoded JSON `{name, entities?, threshold?, allow_degraded?}` | 202, a job and a new document; up to 200 MiB |
| `POST /export` `{document_id, mode, pending, allow_unsupported, save_mapping, mapping_days}` | 202, export with verification, kept in memory |
| `GET /documents/{id}/file` | the verified output (`no-store`); 404 after any change of the review |

**Tests.** `tests/api/test_browser.py` (the routes), `tests/security/test_web.py` (the page, the
code, the processes), `src/api/entry.test.ts` and `browser.test.ts`, and `e2e/browser.spec.ts`:
the real command and the built page in Chrome, with nothing standing in. It checks the whole way
of a document, a dropped file, a PDF's pages, the download, a link used twice, a stopped command,
and after each test that the page asked nothing but the engine and that its policy refused
nothing. With the policy refusing pictures, or an old output still offered after a change of
settings, the tests failed, as they should. `scripts/verify_offline.py` runs the command too.

**Not checked:** Windows; Safari itself (the tests passed in WebKit, its engine).
