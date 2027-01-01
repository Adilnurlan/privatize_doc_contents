# 0043. The window in a browser, on this computer

Status: accepted and built, 2027-01-01. Extends 0011, 0021 and 0024.

## Context

Whoever wants to try the program has to build the window with Node.js, Rust and the system's own
compiler, and for Windows there is no installer yet. The window is a web page already: in a
browser it lacks only what Tauri gives it, which is the engine's address and token, the files'
paths, the two dialogs and the frame's theme.

Three things do not carry over:

* **A page does not learn where a file is.** The API takes paths; a browser gives contents.
* **The token.** The application hands it to its window past everyone else. A page that carried
  it in its HTML would give it to whoever asks for the page, another user of the computer too.
* **The data folder is shared.** `serve` writes a new token there at each start. A second
  engine would replace the one the open application is using.

## Decision

**`privacy-engine web`** starts an engine of its own and opens the page it serves, on
`127.0.0.1:8766`. The port is fixed, as a browser keeps a page's settings by address.

**Two processes, as with the application.** The command starts the engine as a child, on macOS in
the same sandbox profile (0024), and holds its standard input open: when the command ends, also
by a crash, the engine stops. The command opens the browser; the engine never does.

**A file is sent to the engine and comes back, in memory only.**

* `POST /upload`: the file's bytes, and its name and the detection options in one header. The
  limit is the same 200 MiB as for a file on disk; every other request stays at 1 MiB.
* `POST /export`: as `/redact`, without a path. The output is kept only if verification passed.
* `GET /documents/{id}/file`: that output. Any change of the review drops it, and so does the
  start of another export: a file that no longer matches the review is never given out.

**This engine takes no paths.** `/analyze`, `/process` and `/redact` are not there, so nothing the
page does can read or write a file the person did not give it. The application's engine in turn
has none of the three routes above.

**The way in is a code that works once.** The command makes a random code and gives it to the
engine through the pipe. The page sends it to `POST /enter` and gets the token. A code is good for
one use and five minutes, and a new one replaces it. The browser gets it from a private file in the
data folder that leads to the page, so it is not on a command line, which other users can
read; in the address it stands after `#`, which a browser does not send. The token is made for
this run, is held in memory and is never in a file or in the page's HTML.

**The page is a fixed list of files**, read once at the start. There is no path to go astray in.
It comes with a policy that lets it talk to this engine only and lets no other page frame or embed
it.

**One window, built twice.** `npm run build:web` builds the same interface as the application's,
with one constant set (`src/platform.ts`). Where the application asks Tauri, the page asks the
browser: the file dialog, dropped files, the download. The texts differ where the application's
would be untrue in a browser.

## Threats (0021)

| Who | New here | Defence |
| --- | --- | --- |
| A web page in the same browser | asks for the page, the code or the API | `Host` and `Origin` as before, only this page's own origin; the code; the token is kept per tab, never in a cookie (cookies are shared between ports) |
| Another user of the computer | asks for the page, or takes the port first | the page holds no secret; the code is in a private file and works once; the token is new at each start, and the page has the engine prove itself before sending it |
| A hostile document | its name, as the page sends it | kept as a name only, never used as a path; length and characters are checked |
| The browser itself | extensions, history, a synced profile | **not solved**: below |

## Consequences

* **A browser's extensions can read the page, and so the document.** No program can stop that
  from the outside. The page says so, and for real documents the application is the better choice.
* On Windows and Linux the engine has its own guard only (0042), as `serve` has there.
* The output goes where the browser saves files, not next to the source.
* A tab that is closed loses the token. Enter in the terminal opens the page again.
* A reload loses the list of documents, while the engine keeps them until the command stops. The
  page says so.
* Node.js 22 builds the page; Rust and a compiler are not needed.
* Saved mappings are the same as the application's: one store, one key.

## Rejected

* **The token in the page, or in its address for good**: see the context.
* **A cookie.** Every program that listens on another port of 127.0.0.1 would get it.
* **A field for the path.** It works without changing the API, but nobody should have to type
  paths, and the page could ask for any file in the home folder.
* **Files uploaded to a temporary folder.** Copies of originals on the disk, for nothing: the
  parsers work on bytes.
* **Multipart forms.** They need one more package that parses untrusted input.
* **Opening the application's engine to browsers.** It would weaken the application for everyone
  who never uses a browser.
