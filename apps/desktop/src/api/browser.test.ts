import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

import { serverProof } from "./sdk.ts";

const w = globalThis as unknown as Record<string, unknown>;
let answer: () => Response = () => new Response("{}");
const sent: Array<{ url: string; init: RequestInit }> = [];

w.window = {
  __TAURI_INTERNALS__: {
    invoke: async () => ({ base_url: "http://127.0.0.1:8766/api/v1", token: "token" }),
  },
};
w.fetch = async (url: string, init: RequestInit) => {
  const { pathname, searchParams } = new URL(url);
  if (pathname === "/api/v1/handshake") {
    const proof = await serverProof("token", searchParams.get("nonce") ?? "");
    return new Response(JSON.stringify({ proof }));
  }
  sent.push({ url, init });
  return answer();
};

const { download, MAX_FILE_BYTES, upload } = await import("./browser.ts");
const { EngineError, NotFound } = await import("./sdk.ts");

const failsWith = (code: string) => (error: unknown) =>
  error instanceof EngineError && error.code === code;
const accepted = { job_id: "j", document_id: "d" };

beforeEach(() => {
  sent.length = 0;
  answer = () => new Response(JSON.stringify(accepted), { status: 202 });
});

test("a file is sent as it is, its name and the categories in a header", async () => {
  const file = new File(["ИИН 900101300123"], "Договор №5.txt");
  assert.deepEqual(await upload(file, ["KZ_IIN"]), accepted);
  const [{ url, init }] = sent;
  assert.equal(url, "http://127.0.0.1:8766/api/v1/upload");
  const headers = new Headers(init.headers);
  assert.equal(headers.get("Authorization"), "Bearer token");
  assert.deepEqual(JSON.parse(decodeURIComponent(headers.get("X-Document")!)), {
    name: "Договор №5.txt",
    entities: ["KZ_IIN"],
  });
  assert.equal(new TextDecoder().decode(init.body as ArrayBuffer), "ИИН 900101300123");
  assert.equal(init.redirect, "error");
  assert.equal(init.credentials, "omit");
});

test("the engine's default categories are not named", async () => {
  await upload(new File(["x"], "a.txt"), null);
  const about = new Headers(sent[0].init.headers).get("X-Document")!;
  assert.deepEqual(JSON.parse(decodeURIComponent(about)), { name: "a.txt" });
});

test("what is too large or cannot be read is not sent", async () => {
  const large = { name: "a.pdf", size: MAX_FILE_BYTES + 1 } as File;
  await assert.rejects(upload(large, null), failsWith("body_too_large"));
  const folder = { name: "a", size: 96, arrayBuffer: () => Promise.reject(new Error("no")) };
  await assert.rejects(upload(folder as unknown as File, null), failsWith("file_not_read"));
  assert.equal(sent.length, 0);
});

test("the engine's refusals keep their codes", async () => {
  answer = () =>
    new Response(JSON.stringify({ error: { code: "too_many_documents", message: "x" } }), {
      status: 429,
    });
  await assert.rejects(upload(new File(["x"], "a.txt"), null), failsWith("too_many_documents"));
  answer = () => new Response("not json", { status: 500 });
  await assert.rejects(upload(new File(["x"], "a.txt"), null), failsWith("http_error"));
  answer = () => {
    throw new TypeError("fetch failed");
  };
  await assert.rejects(upload(new File(["x"], "a.txt"), null), failsWith("engine_unreachable"));
});

test("the output is handed to the browser under its name", async (context) => {
  context.mock.timers.enable({ apis: ["setTimeout"] });
  const clicked: Array<{ href: string; download: string }> = [];
  w.document = {
    createElement: () => {
      const link = { href: "", download: "", click: () => clicked.push({ ...link }) };
      return link;
    },
  };
  let kept: Blob | null = null;
  context.mock.method(URL, "createObjectURL", (blob: Blob) => {
    kept = blob;
    return "blob:one";
  });
  const revoked = context.mock.method(URL, "revokeObjectURL", () => undefined);
  answer = () => new Response("[PERSON_001]");
  await download("d/1", "a.anonymized.txt");
  assert.equal(sent[0].url, "http://127.0.0.1:8766/api/v1/documents/d%2F1/file");
  assert.equal(await (kept as unknown as Blob).text(), "[PERSON_001]");
  assert.equal(clicked[0].href, "blob:one");
  assert.equal(clicked[0].download, "a.anonymized.txt");
  assert.equal(revoked.mock.callCount(), 0);
  context.mock.timers.tick(60_000);
  assert.equal(revoked.mock.callCount(), 1);
});

test("an output that is gone is an error, and nothing is saved", async () => {
  w.document = { createElement: () => assert.fail("nothing to save") };
  answer = () =>
    new Response(JSON.stringify({ error: { code: "output_not_found", message: "x" } }), {
      status: 404,
    });
  await assert.rejects(
    download("d", "a.txt"),
    (error: unknown) => error instanceof NotFound && error.code === "output_not_found",
  );
});
