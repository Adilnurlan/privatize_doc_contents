// The engine's local API. The window gets its address and token from the application
// (Rust), which first has the engine prove that it holds the token (engine.rs), and
// calls the API directly; the CSP allows only 127.0.0.1:8765. When the engine stops
// answering or refuses the token (it makes a new one each time it starts), the
// connection is asked for again, and so proved again, before the next request.
import { invoke } from "@tauri-apps/api/core";

export interface Connection {
  base_url: string;
  token: string;
}

/** An error of the API: a stable code and a message without paths or values. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

/** Any thrown error as a code and a message, for display. */
export function errorBody(error: unknown): { code: string; message: string } {
  return error instanceof ApiError
    ? { code: error.code, message: error.message }
    : { code: "internal_error", message: String(error) };
}

let connection: Promise<Connection> | null = null;

/** The engine's address and token; asked once, again after a failure. */
export function getConnection(): Promise<Connection> {
  if (connection === null) {
    connection = invoke<Connection>("engine_connection").catch((error: unknown) => {
      connection = null;
      throw new ApiError(0, "engine_unavailable", String(error));
    });
  }
  return connection;
}

/** The exit code of the engine the application started, or null while it runs. */
export function engineExitCode(): Promise<number | null> {
  return invoke<number | null>("engine_exit_code");
}

/** The next request asks the application for the connection again. */
export function forgetConnection(): void {
  connection = null;
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const { base_url, token } = await getConnection();
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${token}`);
  if (init.body !== undefined) headers.set("Content-Type", "application/json");
  let response: Response;
  try {
    response = await fetch(`${base_url}${path}`, { ...init, headers, cache: "no-store" });
  } catch {
    forgetConnection();
    throw new ApiError(0, "engine_unreachable", "The engine does not answer.");
  }
  if (response.status === 401) forgetConnection();
  if (response.status === 204) return undefined as T;
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const error = (body as { error?: { code?: string; message?: string } } | null)?.error;
    throw new ApiError(
      response.status,
      error?.code ?? "http_error",
      error?.message ?? `HTTP ${response.status}`,
    );
  }
  return body as T;
}
