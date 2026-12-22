# 0011. The core of the local API moves from Phase 5 to Phase 3

Status: accepted, 2026-12-22 (approved by the project owner).

## Context

CLAUDE.md puts the local API (FastAPI on `127.0.0.1:8765`) and its security in Phase 5,
after the desktop application (Phase 3). The desktop application is Tauri (Rust and
TypeScript); the engine is Python. The application needs a channel to the engine from
its first screen. Building that channel without authentication or path checks and
securing it later would be placeholder security, which CLAUDE.md forbids.

## Decision

Phase 3 starts with the core of the local API: bound to `127.0.0.1` only, every request
authenticated with a per-install token, file paths validated and restricted, jobs
(`/api/v1/analyze`, `/redact`, `/process`, `/jobs/{id}`, `/documents/{id}/report`,
`/health`), no values in logs. The desktop application uses it like any other client.
Phase 5 keeps the Python and TypeScript SDKs, encrypted mapping storage, security
testing of the packaged application and offline verification of the release.

## Consequences

The desktop application and the API share one code path from the start, so there is no
second, untested route to the engine. The API is designed before the SDKs that wrap it;
changes to it after Phase 3 must keep the application working.

## Rejected

* Calling the CLI from the application: no progress or job state, a process per action,
  and arguments that would carry file paths without the API's checks.
* A temporary API without authentication, secured in Phase 5.
