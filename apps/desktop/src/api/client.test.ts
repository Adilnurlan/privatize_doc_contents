import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

// What the Rust side and the network answer, set per test.
let asked = 0;
let answers: Array<Response | "unreachable"> = [];
const sent: Array<string | null> = [];

const w = globalThis as unknown as Record<string, unknown>;
w.window = {
  __TAURI_INTERNALS__: {
    invoke: async (command: string) => {
      assert.equal(command, "engine_connection");
      asked += 1;
      return { base_url: "http://127.0.0.1:8765/api/v1", token: `token-${asked}` };
    },
  },
};
w.fetch = async (_url: string, init: RequestInit) => {
  sent.push(new Headers(init.headers).get("Authorization"));
  const answer = answers.shift();
  if (answer === undefined || answer === "unreachable") throw new TypeError("fetch failed");
  return answer;
};

const { ApiError, api, forgetConnection } = await import("./client.ts");

const ok = () => new Response(JSON.stringify({ status: "ok" }), { status: 200 });
const refused = () =>
  new Response(JSON.stringify({ error: { code: "unauthorized", message: "x" } }), {
    status: 401,
  });

beforeEach(() => {
  forgetConnection();
  asked = 0;
  answers = [];
  sent.length = 0;
});

test("the connection is asked for once while the engine answers", async () => {
  answers = [ok(), ok()];
  await api("/health");
  await api("/health");
  assert.equal(asked, 1);
  assert.deepEqual(sent, ["Bearer token-1", "Bearer token-1"]);
});

test("after the engine stopped answering, the connection is asked for (and proved) again", async () => {
  answers = ["unreachable", ok()];
  await assert.rejects(api("/health"), (error: unknown) => {
    return error instanceof ApiError && error.code === "engine_unreachable";
  });
  await api("/health");
  assert.equal(asked, 2);
  assert.deepEqual(sent, ["Bearer token-1", "Bearer token-2"]);
});

test("a refused token (the engine started again with a new one) is asked for again", async () => {
  answers = [refused(), ok()];
  await assert.rejects(api("/health"), (error: unknown) => {
    return error instanceof ApiError && error.status === 401;
  });
  await api("/health");
  assert.equal(asked, 2);
  assert.deepEqual(sent, ["Bearer token-1", "Bearer token-2"]);
});
