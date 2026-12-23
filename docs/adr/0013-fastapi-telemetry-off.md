# 0013. FastAPI and uvicorn for the local API, with FastAPI's telemetry off

Status: accepted, 2026-12-23 (Phase 3).

## Context

CLAUDE.md names FastAPI for the local API. The installed FastAPI (0.168) depends on
`opentelemetry-api` and has built-in OpenTelemetry instrumentation: request spans,
metrics, and logs of validation failures and unhandled exceptions, *including their
messages and the request's input*. Without an OpenTelemetry SDK the API package is a
no-op, but an SDK installed by anything else in the environment, or
`FASTAPI_OTEL_AUTO_CONFIGURE=true` with `OTEL_EXPORTER_OTLP_*` variables, would turn it
into an exporter of request data. CLAUDE.md forbids telemetry containing document
information.

## Decision

* FastAPI and plain uvicorn (no `[standard]` extras: no uvloop, httptools or
  watchfiles). httpx only in the dev group, for tests.
* `create_app` passes `telemetry` with tracing, metrics, logs and operation spans off,
  `auto_configure` off, and an `exclude` that skips every request. A test checks the
  configuration and that FastAPI's instrumentation reports itself disabled.
* No OpenTelemetry SDK or exporter is a dependency. The process network guard
  (`engine/offline.py`) still refuses any outbound connection.
* Uvicorn's access log and logging setup are off; the engine's scrubbing handler is the
  only log handler.

## Consequences

`opentelemetry-api` is installed but inert. A FastAPI upgrade must be checked for new
telemetry switches before it is taken.

## Rejected

* Another framework to avoid the dependency: CLAUDE.md names FastAPI, and with telemetry
  off the cost is one inert package.
