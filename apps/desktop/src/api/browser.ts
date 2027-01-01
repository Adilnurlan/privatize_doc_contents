// Files between a browser and the engine (ADR 0043). A page does not learn where a file is,
// so the file itself is sent, and the verified output is fetched back. The engine keeps
// both in memory only.
import { client } from "./client.ts";
import { EngineError, errorFor, Unauthorized, type JobAccepted } from "./sdk.ts";

/** What the engine takes (MAX_SOURCE_BYTES). Asked here too: a browser reports a refusal
 * in the middle of sending as a lost connection. */
export const MAX_FILE_BYTES = 200 * 1024 * 1024;
const TIMEOUT_MS = 120_000;

async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const { port, token } = await client.connect();
  let answer: Response;
  try {
    answer = await fetch(`http://127.0.0.1:${port}/api/v1${path}`, {
      ...init,
      headers: { ...init.headers, Authorization: `Bearer ${token}` },
      cache: "no-store",
      credentials: "omit",
      redirect: "error",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch {
    client.forget();
    throw new EngineError("engine_unreachable", "The engine does not answer.");
  }
  if (answer.ok) return answer;
  const body = (await answer.json().catch(() => null)) as {
    error?: { code: string; message: string };
  } | null;
  const error = errorFor(
    answer.status,
    body?.error?.code ?? "http_error",
    body?.error?.message ?? `The engine answered with status ${answer.status}.`,
  );
  if (error instanceof Unauthorized) client.forget();
  throw error;
}

/** Send a file to be analysed, for `entities` (null: the engine's defaults). */
export async function upload(file: File, entities: string[] | null): Promise<JobAccepted> {
  if (file.size > MAX_FILE_BYTES) {
    throw new EngineError("body_too_large", "The file is too large.");
  }
  // Read first: a folder, or a file that is gone, fails here and not as a lost connection.
  const body = await file.arrayBuffer().catch(() => {
    throw new EngineError("file_not_read", "The browser could not read the file.");
  });
  const about = { name: file.name, ...(entities === null ? {} : { entities }) };
  const answer = await request("/upload", {
    method: "POST",
    headers: {
      "Content-Type": "application/octet-stream",
      // Names have any letters, headers do not.
      "X-Document": encodeURIComponent(JSON.stringify(about)),
    },
    body,
  });
  return (await answer.json()) as JobAccepted;
}

/** Hand the document's last verified output to the browser, which saves it as `name`. */
export async function download(documentId: string, name: string): Promise<void> {
  const answer = await request(`/documents/${encodeURIComponent(documentId)}/file`);
  const url = URL.createObjectURL(await answer.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 60_000); // once the browser has saved it
}
