// Node.js: the engine's token file, and HTTP to 127.0.0.1 through `node:http`.
//
// `node:http` is used instead of fetch: Node's fetch can be told to go through a proxy
// from the environment (NODE_USE_ENV_PROXY, --use-env-proxy), and `node:http` to an
// address never consults one. No redirect is followed and no name is looked up.
//
// The token is read by the engine's rules (engine/paths.py, engine/api/security.py):
// `$PRIVACY_ENGINE_HOME` or the per-user data folder; a link, a file others can read,
// another user's file or a damaged one is refused.
import { constants, closeSync, fstatSync, openSync, readSync } from "node:fs";
import { request as httpRequest } from "node:http";
import { homedir } from "node:os";
import { join } from "node:path";

import {
  Client,
  DEFAULT_PORT,
  HOST,
  validPort,
  type HttpRequest,
  type HttpResponse,
  type Transport,
} from "./client.ts";
import { TokenError } from "./errors.ts";

export * from "./index.ts";

export const HOME_ENV = "PRIVACY_ENGINE_HOME";
export const TOKEN_FILE = "api-token";
const MIN_TOKEN = 32;
const MAX_TOKEN_BYTES = 4096;
/** The longest answer read: a large document's blocks or detections. */
const MAX_ANSWER_BYTES = 512 * 2 ** 20;

/** The engine's data folder, by the engine's rule. */
export function dataDir(env: NodeJS.ProcessEnv = process.env): string {
  const configured = env[HOME_ENV];
  if (configured) {
    return configured.startsWith("~/") ? join(homedir(), configured.slice(2)) : configured;
  }
  if (process.platform === "darwin") {
    return join(homedir(), "Library", "Application Support", "privacy-engine");
  }
  if (process.platform === "win32") {
    return join(env.LOCALAPPDATA ?? homedir(), "privacy-engine");
  }
  return join(env.XDG_DATA_HOME || join(homedir(), ".local", "share"), "privacy-engine");
}

/** The token in `home` (default: the engine's data folder). */
export function readToken(home: string = dataDir()): string {
  const path = join(home, TOKEN_FILE);
  let fd: number;
  try {
    fd = openSync(path, constants.O_RDONLY | (constants.O_NOFOLLOW ?? 0));
  } catch (error) {
    const code = (error as NodeJS.ErrnoException).code;
    if (code === "ENOENT") {
      throw new TokenError(
        "token_missing",
        "No token file: the engine has not been started on this account.",
      );
    }
    throw new TokenError("token_unreadable", `The token file cannot be opened (${code}).`);
  }
  try {
    const info = fstatSync(fd);
    if (!info.isFile()) {
      throw new TokenError("token_unsafe", "The token file is not a regular file.");
    }
    if (process.platform !== "win32") {
      if (info.uid !== process.getuid?.()) {
        throw new TokenError("token_unsafe", "The token file belongs to another user.");
      }
      if (info.mode & 0o077) {
        throw new TokenError("token_unsafe", "The token file is readable by others.");
      }
    }
    const buffer = Buffer.alloc(MAX_TOKEN_BYTES + 1);
    const length = readSync(fd, buffer, 0, buffer.length, 0);
    const token = buffer.subarray(0, length).toString("latin1").trim();
    if (length > MAX_TOKEN_BYTES || token.length < MIN_TOKEN || !/^[\x21-\x7e]+$/.test(token)) {
      throw new TokenError("token_damaged", "The token file is empty or damaged.");
    }
    return token;
  } finally {
    closeSync(fd);
  }
}

/** HTTP to 127.0.0.1 with `node:http`: no proxy, no redirect, no keep-alive. */
export const nodeTransport: Transport = (request: HttpRequest): Promise<HttpResponse> =>
  new Promise((resolve, reject) => {
    const outgoing = httpRequest(
      {
        host: HOST,
        port: request.port,
        path: request.path,
        method: request.method,
        headers: request.headers,
        agent: false,
        timeout: request.timeoutMs,
      },
      (response) => {
        const chunks: Buffer[] = [];
        let size = 0;
        response.on("data", (chunk: Buffer) => {
          size += chunk.length;
          if (size > MAX_ANSWER_BYTES) {
            response.destroy(new Error("the answer is too large"));
            return;
          }
          chunks.push(chunk);
        });
        response.on("end", () =>
          resolve({
            status: response.statusCode ?? 0,
            body: Buffer.concat(chunks).toString("utf8"),
          }),
        );
        response.on("error", reject);
      },
    );
    outgoing.on("timeout", () => outgoing.destroy(new Error("timed out")));
    outgoing.on("error", reject);
    if (request.body !== undefined) outgoing.write(request.body);
    outgoing.end();
  });

export interface NodeClientOptions {
  port?: number;
  /** The engine's data folder, for an engine started with `PRIVACY_ENGINE_HOME`. */
  home?: string;
  /** Give the token instead of reading the token file. */
  token?: string;
  timeoutMs?: number;
}

/** A client of the engine on this computer. The token file is read again whenever the
 * engine refused the token (it makes a new one each time it starts). */
export function nodeClient(options: NodeClientOptions = {}): Client {
  const port = validPort(options.port ?? DEFAULT_PORT);
  const { token, home } = options;
  const clientOptions = {
    connection: async () => ({ port, token: token ?? readToken(home) }),
    transport: nodeTransport,
    ...(options.timeoutMs === undefined ? {} : { timeoutMs: options.timeoutMs }),
  };
  return new Client(clientOptions);
}
