# 0026. The TypeScript SDK: one client for Node.js and the window

Status: accepted, 2026-12-24 (Phase 5, step 6).

## Context

The desktop window had its own client of the local API (`apps/desktop/src/api`). It
had:

* a `fetch` wrapper;
* the token from the application;
* the API's types, written by hand.

A Node.js developer had nothing. The Python SDK ([ADR 0025](0025-python-sdk.md)) set
the rules a client must keep: loopback only, and the engine's proof before the token.
Two TypeScript clients would drift apart, and the window's skipped the proof: it relied
on the application (Rust) having checked it.

Checked before deciding:

* **Offline installation.** `npm install --offline` installs TypeScript and Node's
  types from the npm cache.
* **Node runs the tests directly.** Node 22 strips the types of `.ts` files, so its
  test runner runs them, as the window's unit tests already did.
* **WebCrypto is there.** Its HMAC is available in Node 20+ and in a secure context
  (`tauri://localhost`, `http://localhost`).
* **Node's fetch and proxies.** Node's `fetch` can be told to use the environment's
  proxy (`NODE_USE_ENV_PROXY`, `--use-env-proxy`, since Node 24). `node:http` to an
  address never consults one.

## Decision

`packages/typescript-sdk` holds `@privacy-engine/sdk`. It is strict TypeScript
(`exactOptionalPropertyTypes`, `erasableSyntaxOnly`), with no dependencies.

### One core, two ways to connect

* **The core** is `Client` and `Document`. It holds:
  - the proof, by WebCrypto, compared without stopping at the first difference;
  - waiting for jobs;
  - decisions sent in batches the engine accepts;
  - errors carrying the engine's codes.
* **A `ConnectionSource`** gives the port and the token. It is asked again after the
  engine stopped answering or refused the token, so a restarted engine's new token is
  read and proved again. A request refused for its token is repeated once.
* **A `Transport`** sends one request to `127.0.0.1`:
  - `@privacy-engine/sdk/node`: `node:http`, without an agent, a proxy or a redirect;
    the token file is read by the engine's rules;
  - `fetchTransport` for a window: `fetch` with `redirect: "error"`, `no-store` and no
    credentials.
* **Two kinds of calls:**
  - `analyze`, `process` and `redact` wait for the job;
  - `startAnalyze`, `startProcess`, `startRedact`, `job` and `wait` are for clients
    that show progress, as the window does.

### The window uses the SDK

* `apps/desktop/src/api/client.ts` builds one `Client`:
  - its connection is the application's `engine_connection`, whose address must be
    `http://127.0.0.1:PORT/api/v1`;
  - its transport is `fetchTransport`.
* The React Query hooks stay in the application. The SDK knows nothing of React.
* The API's types live in the SDK (`src/types.ts`); the window re-exports them.
* The SDK is used from its source: a relative import, and `server.fs.allow` in Vite.
  The application's `package.json` and lockfile do not change.

The window now checks the engine's proof itself, after the application did. It costs
one request per connection. A window that is given a wrong connection no longer sends
the token to it. After a refused token the window now repeats the request once,
instead of failing it and connecting again on the next one.

### Codes

* `engine_unreachable`: nothing answers. The Python SDK uses it too now; it used
  `engine_unavailable` before.
* `engine_unavailable`: no connection could be had, e.g. the application could not
  start the engine.
* `handshake_failed`: the program on the port could not prove it is the engine.

The window words all three in Russian.

### Tests

* `test/sdk.test.ts`, with fake engines on loopback:
  - an impostor gets no token;
  - proxy variables, `NODE_USE_ENV_PROXY` included, are not used;
  - a restart: a refused token, a new connection, the proof again, the request
    repeated;
  - an engine that stops answering;
  - error and job codes;
  - batches;
  - the token file refused when unsafe or damaged.
* `test/engine.test.ts`, against a real engine, sandboxed on macOS:
  - the review workflow with a mapping and a restore;
  - `process` in both modes;
  - error codes;
  - a token the engine does not hold.

  `tests/sdk/test_typescript_sdk.py` starts the engine and runs both files with Node,
  so they are part of the test suite. It also compares every interface in `types.ts`
  with the API's schemas: the window's hand-written report type had fallen behind.
* The window's tests cover:
  - its connection: the proof, a restart, an engine that stops answering, an impostor,
    the local address only;
  - its end-to-end workflow, unchanged (Playwright, 24 tests).

## Consequences

* A Node.js program and the window keep the same rules with one implementation.
* The API's types have one copy, checked against the engine.
* Node 20 or newer is needed. A browser page needs a secure context for WebCrypto.
* The SDK is not published. `npm run build` makes `dist/`, ESM with declarations, for
  when a release decides where it goes. Like the Python SDK, it does not start the
  engine (step 7).
* The application imports the SDK by a relative path. The packaged application (step
  7) bundles it the same way.
