// TypeScript client of the privacy engine's local API, with no dependencies.
//
//   import { nodeClient } from "@privacy-engine/sdk/node";      // Node.js
//   const client = nodeClient();                                // 127.0.0.1:8765
//   const result = await client.process("/Users/me/report.docx", "/Users/me/report.anon.docx");
//
// A window builds its own `Client` with `fetchTransport` and a `ConnectionSource`.
// Automatic detection is never complete: look at the output before sharing it.
export {
  Client,
  DEFAULT_PORT,
  Document,
  HOST,
  validPort,
  type ClientOptions,
  type Connection,
  type ConnectionSource,
  type DetectionOptions,
  type ExportOptions,
  type ExportResult,
  type HttpRequest,
  type HttpResponse,
  type RedactOptions,
  type Transport,
  type WaitOptions,
} from "./client.ts";
export * from "./errors.ts";
export { fetchTransport } from "./fetch.ts";
export { serverProof } from "./proof.ts";
export type * from "./types.ts";
