// The client of the privacy engine's local API, for Node.js and for a window (Tauri, a
// browser's secure context). The engine must be running; documents never pass through
// the client: the engine reads and writes them by path.
//
// Before the token is sent, the engine proves it holds it (`/handshake`, an HMAC of a
// random nonce): another program listening on the port gets nothing. When the engine
// stops answering or refuses the token (it makes a new one each time it starts), the
// connection is asked for again, and proved again.
import {
  EngineError,
  EngineUnavailable,
  HandshakeFailed,
  JobTimeout,
  TokenError,
  Unauthorized,
  errorFor,
  jobError,
} from "./errors.ts";
import { newNonce, sameText, serverProof } from "./proof.ts";
import type {
  Block,
  BlockSpan,
  Decision,
  DecisionsResult,
  DeletedResult,
  DetectedEntity,
  DocumentReport,
  DocumentView,
  Health,
  Job,
  JobAccepted,
  Layout,
  ManualEntityResult,
  MappingInfo,
  Mode,
  Formatting,
  PageArea,
  PagePicture,
  PendingPolicy,
  Place,
  Restored,
} from "./types.ts";

export const DEFAULT_PORT = 8765;
export const HOST = "127.0.0.1";
const PREFIX = "/api/v1";
/** At most this many decisions in one request (engine/api/schemas.py). */
const DECISIONS_PER_REQUEST = 10_000;
const POLL_FIRST_MS = 100;
const POLL_MAX_MS = 1_000;
const JOB_TIMEOUT_MS = 30 * 60 * 1000;

/** Where the engine is and its token. The port is on 127.0.0.1, always. */
export interface Connection {
  port: number;
  token: string;
}

/** Gives the connection: read the token file (Node), ask the application (a window).
 * Called again after the engine stopped answering or refused the token. */
export type ConnectionSource = () => Promise<Connection>;

export interface HttpRequest {
  method: "GET" | "POST" | "DELETE";
  port: number;
  /** Path and query, from `/api/v1`. */
  path: string;
  headers: Record<string, string>;
  body?: string;
  timeoutMs: number;
}

export interface HttpResponse {
  status: number;
  body: string;
}

/** One request to 127.0.0.1. Throwing means the engine did not answer. */
export type Transport = (request: HttpRequest) => Promise<HttpResponse>;

export interface ClientOptions {
  connection: ConnectionSource;
  transport: Transport;
  /** For one request; waiting for a job has its own limit. Default 30 s. */
  timeoutMs?: number;
}

export interface DetectionOptions {
  /** Entity types; default: the engine's defaults. */
  entities?: string[];
  threshold?: number;
  /** Continue if a model is missing (detections of its kind are then incomplete). */
  allowDegraded?: boolean;
}

export interface ExportOptions {
  mode?: Mode;
  /** Allow content that cannot be inspected; the report lists it. */
  allowUnsupported?: boolean;
  overwrite?: boolean;
  /** Keep which original each placeholder stands for, encrypted on this computer. */
  saveMapping?: boolean;
  mappingDays?: number;
}

export interface RedactOptions extends ExportOptions {
  /** What happens to detections nobody reviewed. Default `redact`. */
  pending?: PendingPolicy;
}

export interface WaitOptions {
  timeoutMs?: number;
  signal?: AbortSignal;
}

/** A finished export: written only when verified. */
export interface ExportResult {
  documentId: string;
  verified: boolean;
  written: boolean;
  mappingId: string | null;
  report: DocumentReport;
}

export function validPort(port: number): number {
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new RangeError("port must be an integer from 1 to 65535");
  }
  return port;
}

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(signal.reason);
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        reject(signal.reason);
      },
      { once: true },
    );
  });
}

export class Client {
  readonly #source: ConnectionSource;
  readonly #transport: Transport;
  readonly #timeoutMs: number;
  #connection: Promise<Connection> | null = null;

  constructor(options: ClientOptions) {
    this.#source = options.connection;
    this.#transport = options.transport;
    this.#timeoutMs = options.timeoutMs ?? 30_000;
  }

  // --- connection ---------------------------------------------------------------------

  /** Get the connection and have the engine prove it holds the token. Done by the first
   * request; call it to fail early. Concurrent callers share one handshake. */
  connect(): Promise<Connection> {
    if (this.#connection === null) {
      const proved = this.#prove();
      this.#connection = proved;
      proved.catch(() => {
        if (this.#connection === proved) this.#connection = null;
      });
    }
    return this.#connection;
  }

  /** The next request gets the connection again, and proves it again. */
  forget(): void {
    this.#connection = null;
  }

  async #prove(): Promise<Connection> {
    let connection: Connection;
    try {
      connection = await this.#source();
    } catch (error) {
      if (error instanceof EngineError) throw error;
      throw new EngineUnavailable("engine_unavailable", String(error));
    }
    const port = validPort(connection.port);
    const nonce = newNonce();
    const answer = await this.#send("GET", port, `/handshake?nonce=${nonce}`, null);
    const proof = (answer as { proof?: unknown } | null)?.proof;
    if (typeof proof !== "string" || !sameText(proof, await serverProof(connection.token, nonce))) {
      throw new HandshakeFailed(
        "handshake_failed",
        "The program on the port could not prove it is the engine; the token was not sent.",
      );
    }
    return { port, token: connection.token };
  }

  async #send(
    method: HttpRequest["method"],
    port: number,
    path: string,
    token: string | null,
    body?: unknown,
  ): Promise<unknown> {
    const headers: Record<string, string> = { Accept: "application/json" };
    if (token !== null) headers.Authorization = `Bearer ${token}`;
    const request: HttpRequest = {
      method,
      port,
      path: PREFIX + path,
      headers,
      timeoutMs: this.#timeoutMs,
    };
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      request.body = JSON.stringify(body);
    }
    let response: HttpResponse;
    try {
      response = await this.#transport(request);
    } catch {
      this.forget();
      throw new EngineUnavailable("engine_unreachable", "The engine does not answer.");
    }
    if (response.status >= 200 && response.status < 300) {
      return response.body ? JSON.parse(response.body) : undefined;
    }
    let code = "http_error";
    let message = `The engine answered with status ${response.status}.`;
    try {
      const error = (JSON.parse(response.body) as { error?: { code?: string; message?: string } })
        .error;
      if (error?.code) {
        code = error.code;
        message = error.message ?? "";
      }
    } catch {
      // not JSON: keep the generic code
    }
    throw errorFor(response.status, code, message);
  }

  /** A request with the token; after a refused token, connect again and retry once. */
  async call<T>(method: HttpRequest["method"], path: string, body?: unknown): Promise<T> {
    const { port, token } = await this.connect();
    try {
      return (await this.#send(method, port, path, token, body)) as T;
    } catch (error) {
      if (!(error instanceof Unauthorized)) throw error;
      this.forget();
      const again = await this.connect();
      try {
        return (await this.#send(method, again.port, path, again.token, body)) as T;
      } catch (retry) {
        if (retry instanceof Unauthorized) this.forget();
        throw retry;
      }
    }
  }

  // --- the engine ---------------------------------------------------------------------

  /** Wait for an engine that is starting: it answers, has written its new token and
   * proves it holds it. */
  async waitReady(timeoutMs = 60_000): Promise<Health> {
    const deadline = Date.now() + timeoutMs;
    for (;;) {
      try {
        await this.connect();
        return await this.health();
      } catch (error) {
        const starting =
          error instanceof EngineUnavailable ||
          error instanceof HandshakeFailed ||
          error instanceof TokenError;
        if (!starting || Date.now() >= deadline) throw error;
        this.forget();
        await sleep(200);
      }
    }
  }

  health(): Promise<Health> {
    return this.call<Health>("GET", "/health");
  }

  // --- jobs ---------------------------------------------------------------------------

  /** Start analysing the file at `path` (absolute; the engine checks what it may read). */
  startAnalyze(path: string, options: DetectionOptions = {}): Promise<JobAccepted> {
    return this.call<JobAccepted>("POST", "/analyze", { path, ...detection(options) });
  }

  /** Start analysing and exporting in one step, without review. */
  startProcess(
    path: string,
    output: string,
    options: DetectionOptions & ExportOptions = {},
  ): Promise<JobAccepted> {
    return this.call<JobAccepted>("POST", "/process", {
      path,
      ...detection(options),
      ...exporting(output, options),
    });
  }

  /** Start exporting a reviewed document. */
  startRedact(
    documentId: string,
    output: string,
    options: RedactOptions = {},
  ): Promise<JobAccepted> {
    return this.call<JobAccepted>("POST", "/redact", {
      document_id: documentId,
      pending: options.pending ?? "redact",
      ...exporting(output, options),
    });
  }

  job(id: string): Promise<Job> {
    return this.call<Job>("GET", `/jobs/${encodeURIComponent(id)}`);
  }

  /** Wait for a job; a failed job throws its error (`JobFailed` and its kinds). */
  async wait(id: string, options: WaitOptions = {}): Promise<Job> {
    const timeoutMs = options.timeoutMs ?? JOB_TIMEOUT_MS;
    const deadline = Date.now() + timeoutMs;
    let pause = POLL_FIRST_MS;
    for (;;) {
      const job = await this.job(id);
      if (job.status === "succeeded") return job;
      if (job.status === "failed") throw jobError(job);
      if (Date.now() >= deadline) {
        throw new JobTimeout("job_timeout", `The job did not finish in ${timeoutMs} ms.`);
      }
      await sleep(pause, options.signal);
      pause = Math.min(pause * 1.5, POLL_MAX_MS);
    }
  }

  // --- documents ----------------------------------------------------------------------

  /** Analyze a file and wait for the detections. The document stays open in the engine
   * for review until it is removed (or the engine stops). */
  async analyze(path: string, options: DetectionOptions & WaitOptions = {}): Promise<Document> {
    const accepted = await this.startAnalyze(path, options);
    await this.wait(accepted.job_id, options);
    return new Document(this, accepted.document_id);
  }

  /** Analyze and export in one step, without review: every detection is replaced. The
   * output is written only if it passes verification. */
  async process(
    path: string,
    output: string,
    options: DetectionOptions & ExportOptions & WaitOptions = {},
  ): Promise<ExportResult> {
    const accepted = await this.startProcess(path, output, options);
    const job = await this.wait(accepted.job_id, options);
    return new Document(this, accepted.document_id).result(job);
  }

  /** A document already open in the engine. */
  document(id: string): Document {
    return new Document(this, id);
  }

  // --- mappings -----------------------------------------------------------------------

  async mappings(): Promise<MappingInfo[]> {
    return (await this.call<{ mappings: MappingInfo[] }>("GET", "/mappings")).mappings;
  }

  /** Put the originals back into `text` (an AI's answer that carries the placeholders).
   * The result holds the originals: keep it on this computer. */
  restore(mappingId: string, text: string): Promise<Restored> {
    return this.call<Restored>("POST", `/mappings/${encodeURIComponent(mappingId)}/restore`, {
      text,
    });
  }

  async deleteMapping(mappingId: string): Promise<void> {
    await this.call<void>("DELETE", `/mappings/${encodeURIComponent(mappingId)}`);
  }

  /** Every mapping and the storage key; returns how many there were. */
  async deleteAllMappings(): Promise<number> {
    return (await this.call<DeletedResult>("DELETE", "/mappings")).deleted;
  }
}

/** A document open in the engine: its detections, the review, the export. */
export class Document {
  readonly id: string;
  readonly #client: Client;

  constructor(client: Client, id: string) {
    this.#client = client;
    this.id = id;
  }

  #path(suffix = ""): string {
    return `/documents/${encodeURIComponent(this.id)}${suffix}`;
  }

  info(): Promise<DocumentView> {
    return this.#client.call<DocumentView>("GET", this.#path());
  }

  /** The detections. Each holds its original value: never log them. */
  async entities(): Promise<DetectedEntity[]> {
    return (await this.#client.call<{ entities: DetectedEntity[] }>("GET", this.#path("/entities")))
      .entities;
  }

  /** The document's text, block by block. */
  async blocks(): Promise<Block[]> {
    return (await this.#client.call<{ blocks: Block[] }>("GET", this.#path("/blocks"))).blocks;
  }

  /** Apply review decisions (in batches the engine accepts); returns how many changed. */
  async decide(decisions: Decision[]): Promise<number> {
    let changed = 0;
    for (let i = 0; i < decisions.length; i += DECISIONS_PER_REQUEST) {
      const batch = decisions.slice(i, i + DECISIONS_PER_REQUEST);
      changed += (
        await this.#client.call<DecisionsResult>("POST", this.#path("/decisions"), {
          decisions: batch,
        })
      ).changed;
    }
    return changed;
  }

  approve(
    entity: DetectedEntity | string,
    options: { replacement?: string; everywhere?: boolean } = {},
  ): Promise<number> {
    const decision: Decision = {
      entity_id: typeof entity === "string" ? entity : entity.id,
      status: "approved",
      scope: options.everywhere === false ? "one" : "everywhere",
    };
    if (options.replacement !== undefined) decision.replacement = options.replacement;
    return this.decide([decision]);
  }

  /** Keep the value: it is not sensitive (a false positive). */
  reject(entity: DetectedEntity | string, options: { everywhere?: boolean } = {}): Promise<number> {
    return this.decide([
      {
        entity_id: typeof entity === "string" ? entity : entity.id,
        status: "rejected",
        scope: options.everywhere === false ? "one" : "everywhere",
      },
    ]);
  }

  /**
   * Mark a value the engine missed; every occurrence is found. Returns how many. The type
   * "OTHER" is for any text at all, a whole clause for example (up to 5000 characters).
   */
  async add(value: string, entityType: string): Promise<number> {
    return (
      await this.#client.call<ManualEntityResult>("POST", this.#path("/manual"), {
        value,
        entity_type: entityType,
      })
    ).added;
  }

  /** The sizes of the pages (PDF, image files), and where each detection is on them. */
  layout(): Promise<Layout> {
    return this.#client.call<Layout>("GET", this.#path("/layout"));
  }

  /** Where pieces of the text are on the pages, for each of `spans` (at most 2000), in
   * the same order. An empty list for text outside the pages. */
  async placesOf(spans: BlockSpan[]): Promise<Place[][]> {
    return (await this.#client.call<{ places: Place[][] }>("POST", this.#path("/places"), { spans })).places;
  }

  /** A picture of page `number` (from 1), `width` pixels wide (100 to 3000). With
   * `after`: as the export would leave it now, the values replaced that way. Only the
   * export itself is checked. */
  page(number: number, width = 1200, after?: Mode): Promise<PagePicture> {
    const query = `width=${width}${after === undefined ? "" : `&after=${after}`}`;
    return this.#client.call<PagePicture>("GET", this.#path(`/pages/${number}?${query}`));
  }

  /** Headings, bold text, lists, alignment, and the pictures in the text (DOCX, XLSX). */
  formatting(): Promise<Formatting> {
    return this.#client.call<Formatting>("GET", this.#path("/formatting"));
  }

  /** Picture `number` (from 1) of `formatting().pictures`, at most `width` pixels wide.
   * With `after`: as the export would leave it now. */
  picture(number: number, width = 1200, after?: Mode): Promise<PagePicture> {
    const query = `width=${width}${after === undefined ? "" : `&after=${after}`}`;
    return this.#client.call<PagePicture>("GET", this.#path(`/pictures/${number}?${query}`));
  }

  async areas(): Promise<PageArea[]> {
    return (await this.#client.call<{ areas: PageArea[] }>("GET", this.#path("/areas"))).areas;
  }

  /** Set the areas to paint over: this list replaces the one before. */
  async setAreas(areas: PageArea[]): Promise<PageArea[]> {
    return (await this.#client.call<{ areas: PageArea[] }>("POST", this.#path("/areas"), { areas }))
      .areas;
  }

  /** Export with the review's decisions; written only if it passes verification. */
  async redact(output: string, options: RedactOptions & WaitOptions = {}): Promise<ExportResult> {
    const accepted = await this.#client.startRedact(this.id, output, options);
    return this.result(await this.#client.wait(accepted.job_id, options));
  }

  /** The report of the last export: counts and checksums, never values. */
  report(): Promise<DocumentReport> {
    return this.#client.call<DocumentReport>("GET", this.#path("/report"));
  }

  /** Close the document: the engine forgets it and its detections. */
  async remove(): Promise<void> {
    await this.#client.call<void>("DELETE", this.#path());
  }

  /** The finished export of `job`, with the report. */
  async result(job: Job): Promise<ExportResult> {
    return {
      documentId: this.id,
      verified: job.verified === true,
      written: job.written === true,
      mappingId: job.mapping_id,
      report: await this.report(),
    };
  }
}

function detection(options: DetectionOptions): Record<string, unknown> {
  const body: Record<string, unknown> = { allow_degraded: options.allowDegraded ?? false };
  if (options.entities !== undefined) body.entities = options.entities;
  if (options.threshold !== undefined) body.threshold = options.threshold;
  return body;
}

function exporting(output: string, options: ExportOptions): Record<string, unknown> {
  const body: Record<string, unknown> = {
    output_path: output,
    mode: options.mode ?? "placeholder",
    allow_unsupported: options.allowUnsupported ?? false,
    overwrite: options.overwrite ?? false,
    save_mapping: options.saveMapping ?? false,
  };
  if (options.mappingDays !== undefined) body.mapping_days = options.mappingDays;
  return body;
}
