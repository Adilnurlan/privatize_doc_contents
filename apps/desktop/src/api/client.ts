// The engine's local API, through the SDK. The window gets the engine's address and
// token from the application (Rust), which first has the engine prove that it holds
// the token (engine.rs); the SDK has it prove so again before the token is sent, and
// calls the API directly. The CSP allows only 127.0.0.1:8765. When the engine stops
// answering or refuses the token (it makes a new one each time it starts), the
// connection is asked for again, and so proved again. In a browser there is no
// application: the page comes from the engine itself, and gets the token as entry.ts says.
import { invoke } from "@tauri-apps/api/core";

import { inBrowser } from "../platform.ts";
import { browserConnection } from "./entry.ts";
import {
  Client,
  EngineError,
  EngineUnavailable,
  fetchTransport,
  validPort,
  type Connection,
} from "./sdk.ts";

/** What the application gives the window. */
interface AppConnection {
  base_url: string;
  token: string;
}

/** The port of the engine's address, which must be http://127.0.0.1:PORT/api/v1. */
export function portOf(baseUrl: string): number {
  const match = /^http:\/\/127\.0\.0\.1:(\d{1,5})\/api\/v1$/.exec(baseUrl);
  if (!match) {
    throw new EngineUnavailable("engine_unavailable", "The engine's address is not local.");
  }
  return validPort(Number(match[1]));
}

async function applicationConnection(): Promise<Connection> {
  let given: AppConnection;
  try {
    given = await invoke<AppConnection>("engine_connection");
  } catch (error) {
    throw new EngineUnavailable("engine_unavailable", String(error));
  }
  return { port: portOf(given.base_url), token: given.token };
}

export const client = new Client({
  connection: inBrowser ? browserConnection : applicationConnection,
  transport: fetchTransport,
});
// A new link opened in this same tab changes only what stands after "#": the page is not
// loaded again, so the code is taken at the next request.
if (inBrowser) window.addEventListener("hashchange", () => client.forget());

/** Any thrown error as a code and a message, for display. */
export function errorBody(error: unknown): { code: string; message: string } {
  return error instanceof EngineError
    ? { code: error.code, message: error.message }
    : { code: "internal_error", message: String(error) };
}

/** The exit code of the engine the application started, or null while it runs (and in a
 * browser, which did not start it). */
export function engineExitCode(): Promise<number | null> {
  return inBrowser ? Promise.resolve(null) : invoke<number | null>("engine_exit_code");
}
