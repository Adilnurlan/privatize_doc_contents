// The SDK on its own, against fake engines on loopback: the server's proof, the token
// file, proxies, errors, reconnecting. The real engine: engine.test.ts.
import assert from "node:assert/strict";
import { chmodSync, mkdirSync, mkdtempSync, symlinkSync, writeFileSync } from "node:fs";
import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";

import {
  Client,
  EngineUnavailable,
  HandshakeFailed,
  JobTimeout,
  NotFound,
  PendingReview,
  TokenError,
  Unauthorized,
  dataDir,
  nodeClient,
  nodeTransport,
  readToken,
  serverProof,
  validPort,
} from "../src/node.ts";

const TOKEN = "t".repeat(43);
const HEALTH = {
  status: "ok",
  version: "9.9.9",
  offline: true,
  formats: ["text"],
  entity_types: ["KZ_IIN"],
  default_entity_types: ["KZ_IIN"],
  key_store: "file",
  network_attempts: {},
  sandboxed: false,
  models: { ner: "verified", ocr: "missing", tesseract: false },
};

type Route = (request: IncomingMessage, body: string) => [number, unknown];

interface Fake {
  port: number;
  /** Path and Authorization header of each request. */
  seen: Array<[string, string | undefined]>;
  token: string;
  routes: Record<string, Route>;
}

const servers: Array<{ close: () => void }> = [];
after(() => {
  for (const server of servers) server.close();
});

async function fake(routes: Record<string, Route> = {}): Promise<Fake> {
  const state: Fake = { port: 0, seen: [], token: TOKEN, routes };
  const server = createServer((request: IncomingMessage, response: ServerResponse) => {
    let body = "";
    request.on("data", (chunk: Buffer) => (body += chunk.toString()));
    request.on("end", async () => {
      const url = new URL(request.url ?? "/", "http://127.0.0.1");
      state.seen.push([url.pathname, request.headers.authorization]);
      let status = 404;
      let answer: unknown = { error: { code: "not_found", message: "x" } };
      if (url.pathname === "/api/v1/handshake") {
        status = 200;
        answer = { proof: await serverProof(state.token, url.searchParams.get("nonce") ?? "") };
      } else if (state.routes[url.pathname]) {
        [status, answer] = state.routes[url.pathname]!(request, body);
      }
      const data = JSON.stringify(answer);
      response.writeHead(status, { "Content-Type": "application/json" });
      response.end(data);
    });
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  servers.push(server);
  state.port = (server.address() as AddressInfo).port;
  return state;
}

const health: Route = () => [200, { ...HEALTH, added_by_a_newer_engine: 1 }];

test("the proof is the engine's", async () => {
  // engine.api.security.server_proof("t" * 43, "n" * 22)
  assert.equal(
    await serverProof(TOKEN, "n".repeat(22)),
    "eceb20a593879ddf8a8052e6807d150322aa6ce998c80bfcdb2866f0a542eeb7",
  );
});

test("the token is sent only after the proof", async () => {
  const engine = await fake({ "/api/v1/health": health });
  const answer = await nodeClient({ port: engine.port, token: TOKEN }).health();
  assert.equal(answer.version, "9.9.9");
  assert.deepEqual(engine.seen, [
    ["/api/v1/handshake", undefined],
    ["/api/v1/health", `Bearer ${TOKEN}`],
  ]);
});

test("an impostor on the port never gets the token", async () => {
  const impostor = await fake({ "/api/v1/health": health });
  impostor.token = "another program's guess, not the token";
  await assert.rejects(nodeClient({ port: impostor.port, token: TOKEN }).health(), HandshakeFailed);
  assert.deepEqual(impostor.seen, [["/api/v1/handshake", undefined]]);
});

test("proxy settings are never used", async () => {
  const proxy = await fake();
  const engine = await fake({ "/api/v1/health": health });
  const saved = { ...process.env };
  try {
    for (const name of ["HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"]) {
      process.env[name] = `http://127.0.0.1:${proxy.port}`;
    }
    process.env.NODE_USE_ENV_PROXY = "1";
    assert.equal((await nodeClient({ port: engine.port, token: TOKEN }).health()).status, "ok");
  } finally {
    process.env = saved;
  }
  assert.deepEqual(proxy.seen, []);
  assert.equal(engine.seen.length, 2);
});

test("a refused token: the connection is asked for again, proved again, once", async () => {
  const fresh = "new".padEnd(43, "x");
  let current = TOKEN;
  const engine = await fake({
    "/api/v1/health": (request) =>
      request.headers.authorization === `Bearer ${current}`
        ? [200, HEALTH]
        : [401, { error: { code: "unauthorized", message: "A valid token is required." } }],
  });
  let asked = 0;
  const client = new Client({
    connection: async () => {
      asked += 1;
      return { port: engine.port, token: current };
    },
    transport: nodeTransport,
  });
  assert.equal((await client.health()).status, "ok");
  // The engine restarts with a new token: the next request is refused, the client asks
  // for the connection again, the engine proves the new token, the request is repeated.
  current = fresh;
  engine.token = fresh;
  assert.equal((await client.health()).status, "ok");
  assert.equal(asked, 2);
  assert.deepEqual(
    engine.seen.map(([path]) => path),
    [
      "/api/v1/handshake",
      "/api/v1/health",
      "/api/v1/health",
      "/api/v1/handshake",
      "/api/v1/health",
    ],
  );

  // A token that the engine proves but still refuses is not retried twice.
  engine.routes["/api/v1/mappings"] = () => [401, { error: { code: "unauthorized", message: "" } }];
  await assert.rejects(client.mappings(), Unauthorized);
});

test("an engine that stops answering is asked for again", async () => {
  const engine = await fake({ "/api/v1/health": health });
  let asked = 0;
  let port = 1;
  const client = new Client({
    connection: async () => {
      asked += 1;
      return { port, token: TOKEN };
    },
    transport: nodeTransport,
  });
  await assert.rejects(client.health(), (error: unknown) => {
    return error instanceof EngineUnavailable && error.code === "engine_unreachable";
  });
  port = engine.port;
  assert.equal((await client.health()).status, "ok");
  assert.equal(asked, 2);
});

test("errors carry the engine's codes; failed jobs their reason", async () => {
  const engine = await fake({
    "/api/v1/jobs/missing": () => [404, { error: { code: "job_not_found", message: "No job." } }],
    "/api/v1/jobs/refused": () => [
      200,
      {
        id: "refused",
        kind: "redact",
        status: "failed",
        stage: "exporting",
        document_id: "d",
        error: { code: "pending_review", message: "2 detection(s) are not reviewed yet." },
        verified: null,
        written: null,
        mapping_id: null,
      },
    ],
    "/api/v1/jobs/slow": () => [
      200,
      { id: "slow", kind: "analyze", status: "running", stage: "detecting", document_id: "d" },
    ],
  });
  const client = nodeClient({ port: engine.port, token: TOKEN });
  await assert.rejects(client.job("missing"), (error: unknown) => {
    return error instanceof NotFound && error.code === "job_not_found" && error.status === 404;
  });
  await assert.rejects(client.wait("refused"), (error: unknown) => {
    return error instanceof PendingReview && error.job.stage === "exporting";
  });
  await assert.rejects(client.wait("slow", { timeoutMs: 300 }), JobTimeout);
});

test("decisions go in batches the engine accepts", async () => {
  const sizes: number[] = [];
  const engine = await fake({
    "/api/v1/documents/d/decisions": (_request, body) => {
      const count = (JSON.parse(body) as { decisions: unknown[] }).decisions.length;
      sizes.push(count);
      return [200, { changed: count }];
    },
  });
  const decisions = Array.from({ length: 25_000 }, (_, i) => ({
    entity_id: `e${i}`,
    status: "approved" as const,
  }));
  const document = nodeClient({ port: engine.port, token: TOKEN }).document("d");
  const changed = await document.decide(decisions);
  assert.equal(changed, 25_000);
  assert.deepEqual(sizes, [10_000, 10_000, 5_000]);
});

test("only real ports", () => {
  for (const port of [0, 65536, 1.5, Number.NaN]) assert.throws(() => validPort(port), RangeError);
});

// --- the token file ---------------------------------------------------------------------

function home(): string {
  return mkdtempSync(join(tmpdir(), "sdk-token-"));
}

function tokenFile(folder: string, text = `${TOKEN}\n`, mode = 0o600): string {
  const path = join(folder, "api-token");
  writeFileSync(path, text);
  chmodSync(path, mode);
  return path;
}

test("the token is read from the engine's folder", () => {
  const folder = home();
  tokenFile(folder);
  assert.equal(readToken(folder), TOKEN);
});

const unsafe: Array<[string, (folder: string) => void, string]> = [
  ["missing", () => {}, "token_missing"],
  ["readable by others", (folder) => tokenFile(folder, `${TOKEN}\n`, 0o644), "token_unsafe"],
  ["damaged", (folder) => tokenFile(folder, "short"), "token_damaged"],
  ["not text", (folder) => tokenFile(folder, "\u00e9".repeat(40)), "token_damaged"],
  ["a folder", (folder) => mkdirSync(join(folder, "api-token")), "token_unsafe"],
  [
    "a link",
    (folder) => {
      const elsewhere = home();
      symlinkSync(tokenFile(elsewhere), join(folder, "api-token"));
    },
    "token_unreadable",
  ],
];

for (const [name, setup, code] of unsafe) {
  test(`a token file that is ${name} is refused`, { skip: process.platform === "win32" }, () => {
    const folder = home();
    setup(folder);
    assert.throws(() => readToken(folder), (error: unknown) => {
      return error instanceof TokenError && error.code === code;
    });
  });
}

test("the data folder is found by the engine's rule", () => {
  assert.equal(dataDir({ PRIVACY_ENGINE_HOME: "/tmp/engine-home" }), "/tmp/engine-home");
  if (process.platform === "darwin") {
    assert.match(dataDir({}), /Library\/Application Support\/privacy-engine$/);
  }
});
