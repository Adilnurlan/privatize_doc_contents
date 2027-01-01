import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

const w = globalThis as unknown as Record<string, unknown>;
const stored = new Map<string, string>();
const page = { hash: "", port: "8766" };
/** The codes the engine lets in, and what it was sent (with the address at that moment). */
let codes: string[] = [];
let engineRuns = true;
const sent: Array<[string, unknown, string]> = [];

w.location = page;
w.history = {
  replaceState: (_state: unknown, _title: string, url: string) => {
    assert.equal(url, "/");
    page.hash = "";
  },
};
w.sessionStorage = {
  getItem: (key: string) => stored.get(key) ?? null,
  setItem: (key: string, value: string) => void stored.set(key, value),
};
w.fetch = async (url: string, init: RequestInit) => {
  sent.push([url, init.body, page.hash]);
  if (!engineRuns) throw new TypeError("fetch failed");
  const at = codes.indexOf(init.body as string);
  if (at < 0) return new Response("{}", { status: 403 });
  codes.splice(at, 1);
  return new Response(JSON.stringify({ token: `token-of-${init.body as string}` }));
};

const { browserConnection, NO_ENTRY } = await import("./entry.ts");
const { EngineUnavailable } = await import("./sdk.ts");

const unavailable = (code: string) => (error: unknown) =>
  error instanceof EngineUnavailable && error.code === code;

beforeEach(() => {
  stored.clear();
  page.hash = "";
  codes = ["good"];
  engineRuns = true;
  sent.length = 0;
});

test("the code leaves the address, then gives the token, once", async () => {
  page.hash = "#good";
  assert.deepEqual(await browserConnection(), { port: 8766, token: "token-of-good" });
  assert.deepEqual(sent, [["/enter", "good", ""]]);
  // A reload: nothing is asked for, the tab still has the token.
  assert.deepEqual(await browserConnection(), { port: 8766, token: "token-of-good" });
  assert.equal(sent.length, 1);
});

test("without a code and a token there is no way in", async () => {
  await assert.rejects(browserConnection(), unavailable(NO_ENTRY));
  assert.equal(sent.length, 0);
});

test("a used code opens nothing, and leaves a tab that is in as it is", async () => {
  page.hash = "#used";
  await assert.rejects(browserConnection(), unavailable(NO_ENTRY));
  assert.equal(page.hash, "");
  page.hash = "#good";
  await browserConnection();
  page.hash = "#used";
  assert.equal((await browserConnection()).token, "token-of-good");
});

test("a new code replaces the token of an engine that is gone", async () => {
  page.hash = "#good";
  await browserConnection();
  codes = ["next"];
  page.hash = "#next";
  assert.equal((await browserConnection()).token, "token-of-next");
});

test("an engine that does not answer is said to be so", async () => {
  engineRuns = false;
  page.hash = "#good";
  await assert.rejects(browserConnection(), unavailable("engine_unreachable"));
  assert.equal(page.hash, "");
});
