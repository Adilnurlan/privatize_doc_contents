import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

import { serverProof } from "./sdk.ts";

// What the Rust side and the engine answer, set per test.
let asked = 0;
let baseUrl = "http://127.0.0.1:8765/api/v1";
/** The token the engine holds, which it proves at the handshake. */
let engineToken = "token-1";
let answers: Array<(() => Response) | "unreachable"> = [];
const sent: Array<[string, string | null]> = [];

const w = globalThis as unknown as Record<string, unknown>;
w.window = {
  __TAURI_INTERNALS__: {
    invoke: async (command: string) => {
      assert.equal(command, "engine_connection");
      asked += 1;
      return { base_url: baseUrl, token: `token-${asked}` };
    },
  },
};
w.fetch = async (url: string, init: RequestInit) => {
  const { pathname, searchParams } = new URL(url);
  sent.push([pathname, new Headers(init.headers).get("Authorization")]);
  if (pathname === "/api/v1/handshake") {
    const proof = await serverProof(engineToken, searchParams.get("nonce") ?? "");
    return new Response(JSON.stringify({ proof }), { status: 200 });
  }
  const answer = answers.shift();
  if (answer === undefined || answer === "unreachable") throw new TypeError("fetch failed");
  return answer();
};

const { client, portOf } = await import("./client.ts");
const { EngineUnavailable, HandshakeFailed } = await import("./sdk.ts");

const health = { status: "ok" };
const ok = () => new Response(JSON.stringify(health), { status: 200 });
const refused = () =>
  new Response(JSON.stringify({ error: { code: "unauthorized", message: "x" } }), {
    status: 401,
  });

beforeEach(() => {
  client.forget();
  asked = 0;
  baseUrl = "http://127.0.0.1:8765/api/v1";
  engineToken = "token-1";
  answers = [];
  sent.length = 0;
});

test("the engine proves itself once; then the token goes with each request", async () => {
  answers = [ok, ok];
  await client.health();
  await client.health();
  assert.equal(asked, 1);
  assert.deepEqual(sent, [
    ["/api/v1/handshake", null],
    ["/api/v1/health", "Bearer token-1"],
    ["/api/v1/health", "Bearer token-1"],
  ]);
});

test("after the engine stopped answering, the connection is asked for again", async () => {
  answers = ["unreachable", ok];
  await assert.rejects(client.health(), (error: unknown) => {
    return error instanceof EngineUnavailable && error.code === "engine_unreachable";
  });
  engineToken = "token-2";
  await client.health();
  assert.equal(asked, 2);
  assert.deepEqual(sent.slice(2), [
    ["/api/v1/handshake", null],
    ["/api/v1/health", "Bearer token-2"],
  ]);
});

test("a refused token (a restarted engine) is asked for again, the request repeated", async () => {
  answers = [ok, refused, ok];
  await client.health();
  engineToken = "token-2";
  assert.deepEqual(await client.health(), health);
  assert.equal(asked, 2);
  assert.deepEqual(sent.slice(2), [
    ["/api/v1/health", "Bearer token-1"],
    ["/api/v1/handshake", null],
    ["/api/v1/health", "Bearer token-2"],
  ]);
});

test("a program that cannot prove the token never gets it", async () => {
  engineToken = "someone else's";
  await assert.rejects(client.health(), HandshakeFailed);
  assert.deepEqual(sent, [["/api/v1/handshake", null]]);
});

test("only the engine's local address is used", () => {
  assert.equal(portOf("http://127.0.0.1:8765/api/v1"), 8765);
  for (const url of [
    "http://localhost:8765/api/v1",
    "http://10.0.0.1:8765/api/v1",
    "https://127.0.0.1:8765/api/v1",
    "http://127.0.0.1:0/api/v1",
  ]) {
    assert.throws(() => portOf(url));
  }
});
