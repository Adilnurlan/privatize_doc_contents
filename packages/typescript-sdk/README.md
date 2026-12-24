# @privacy-engine/sdk

A TypeScript client of the privacy engine's local API, with no dependencies. It runs in
Node.js 20+ and in a window: the desktop application uses it, and so can a page in a
browser's secure context. The engine detects and removes personal and confidential
information from documents, on this computer.

* It talks to `127.0.0.1` and nowhere else.
* Before the token is sent, the engine proves it holds it. Another program listening
  on the port gets nothing (`HandshakeFailed`).
* Documents never pass through the SDK: the engine reads and writes them by path, in
  the folders it allows.

Automatic detection is never complete. Look at the output before you share it.

## Node.js

The engine must be running: the desktop application, or `privacy-engine serve`.
`nodeClient` reads the engine's token file by the engine's rules:

* `$PRIVACY_ENGINE_HOME`, or the per-user data folder;
* a link, a file others can read, another user's file or a damaged one is refused.

It sends requests with `node:http`, which consults no proxy, follows no redirect and
looks no name up.

```ts
import { nodeClient } from "@privacy-engine/sdk/node";

const client = nodeClient(); // 127.0.0.1:8765; { port, home, token } otherwise
await client.waitReady();

// In one step, without review: every detection is replaced.
const result = await client.process("/Users/me/contract.docx", "/Users/me/contract.anon.docx");
console.log(result.verified, result.report.replaced_by_type);

// With review.
const document = await client.analyze("/Users/me/contract.docx");
for (const entity of await document.entities()) {
  // entity.original_text is the value: never log it
  if (entity.entity_type === "ORGANIZATION" && entity.score < 0.6) await document.reject(entity);
}
await document.add("Falcon Holding", "ORGANIZATION"); // something the engine missed
const reviewed = await document.redact("/Users/me/contract.reviewed.docx", { saveMapping: true });

// Put the originals back into an AI's answer that carries the placeholders.
const restored = await client.restore(reviewed.mappingId!, "… [PERSON_001] signed …");
console.log(restored.text); // holds the originals: keep it on this computer
await document.remove();
```

Paths must be absolute.

## A window

A window cannot read the token file. It builds the client with the connection its
application gives, and `fetchTransport`:

```ts
import { Client, fetchTransport } from "@privacy-engine/sdk";

const client = new Client({
  connection: async () => ({ port: 8765, token: await askTheApplication() }),
  transport: fetchTransport,
});
```

The connection is asked for again, and proved again, after the engine stopped
answering or refused the token: it makes a new one each time it starts. The proof uses
WebCrypto, so the page must be a secure context (`tauri://localhost`,
`http://localhost`). Its Content Security Policy should allow only the engine's
address.

## Jobs

`analyze`, `process` and `Document.redact` wait for their job. For a progress display,
`startAnalyze`, `startProcess` and `startRedact` return the job at once. `job(id)`
reads its stage, and `wait(id, { timeoutMs, signal })` waits for it.

## Errors

Every error is an `EngineError` with the engine's stable `code` and the HTTP `status`
when there was one. Messages hold no path and no value.

| Error | Raised when |
|---|---|
| `EngineUnavailable` | nothing answers (`engine_unreachable`), or no connection could be had (`engine_unavailable`) |
| `HandshakeFailed` | the program on the port is not the engine |
| `TokenError` | the token file is missing, unsafe or damaged |
| `NotFound`, `PathNotAllowed`, `Conflict`, `BadRequest`, `Unauthorized` | a 404, 403, 409, 400 or 422, 401 |
| `JobFailed` | a job failed; subclasses below |
| `DocumentTooComplex`, `AnalysisTooLong`, `UnreadableDocument`, `ExportRefused`, `PendingReview`, `VerificationFailed`, `ModelMissing` | the job's reason |
| `JobTimeout` | waiting for a job ran out of time |

## Development

```bash
npm install --offline     # TypeScript and Node's types, from the npm cache
npm run typecheck
npm test                  # against fake engines; the real-engine tests are skipped
npm run build             # dist/: ESM and .d.ts
uv run pytest tests/sdk   # from the repository: also against a real engine
```

Design: `docs/adr/0026-typescript-sdk.md`.
