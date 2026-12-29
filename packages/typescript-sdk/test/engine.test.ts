// The SDK against a real engine. tests/sdk/test_typescript_sdk.py starts one and runs
// this file with its port, data folder and documents folder; without them it is
// skipped. Values are invented.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";

import {
  BadRequest,
  Conflict,
  HandshakeFailed,
  NotFound,
  PathNotAllowed,
  PendingReview,
  nodeClient,
} from "../src/node.ts";

const PORT = Number(process.env.PRIVACY_ENGINE_SDK_TEST_PORT);
const HOME = process.env.PRIVACY_ENGINE_SDK_TEST_HOME ?? "";
const DOCUMENTS = process.env.PRIVACY_ENGINE_SDK_TEST_DOCUMENTS ?? "";
const skip = !PORT || !HOME || !DOCUMENTS ? "no engine to test against" : false;

const IIN = "900101300123";
const EMAIL = "aigerim.testova@example.kz";
const TEXT =
  `Клиент: Айгерим Тестова, ИИН ${IIN}, почта ${EMAIL}.\n` +
  `Повторно: ИИН ${IIN}. Сервер 10.20.30.40, сотрудник Иван Тестов.\n`;
const DETERMINISTIC = ["KZ_IIN", "EMAIL_ADDRESS", "IP_ADDRESS"];

function documentAt(name: string): string {
  const path = join(DOCUMENTS, `ts-${name}`);
  writeFileSync(path, TEXT);
  return path;
}

const client = () => nodeClient({ port: PORT, home: HOME });

test("health: the engine proves itself, offline, sandboxed on macOS", { skip }, async () => {
  const health = await client().waitReady();
  assert.equal(health.status, "ok");
  assert.equal(health.offline, true);
  assert.deepEqual(health.network_attempts, {});
  if (process.platform === "darwin") assert.equal(health.sandboxed, true);
});

test("analyze, review and redact with a mapping, then restore", { skip }, async () => {
  const engine = client();
  const document = await engine.analyze(documentAt("review.txt"));
  const info = await document.info();
  assert.equal(info.status, "ready");
  assert.equal(info.found.KZ_IIN, 2);

  const byValue = new Map((await document.entities()).map((e) => [e.original_text, e]));
  assert.ok(byValue.has(IIN) && byValue.has(EMAIL) && byValue.has("10.20.30.40"));
  assert.ok((await document.blocks()).some((b) => b.text.startsWith("Клиент")));

  assert.equal(await document.approve(byValue.get(IIN)!, { replacement: "[ИИН]" }), 2);
  assert.equal(await document.reject(byValue.get("10.20.30.40")!), 1);
  assert.ok((await document.add("Тестов", "PERSON")) >= 1);

  const output = join(DOCUMENTS, "ts-review.out.txt");
  const result = await document.redact(output, { saveMapping: true });
  assert.equal(result.written, true);
  assert.equal(result.verified, true);
  assert.equal(result.report.verification?.passed, true);
  assert.match(result.report.statement, /never complete/);
  const written = readFileSync(output, "utf8");
  assert.ok(!written.includes(IIN) && !written.includes(EMAIL));
  assert.ok(written.includes("[ИИН]"));
  assert.ok(written.includes("10.20.30.40")); // rejected: kept on purpose

  const mappingId = result.mappingId!;
  assert.ok((await engine.mappings()).some((m) => m.id === mappingId));
  const email = (await document.entities()).find((e) => e.original_text === EMAIL)!;
  const placeholder = email.replacement_override ?? email.suggested_replacement;
  const restored = await engine.restore(mappingId, `Ответ ИИ: напишите на ${placeholder}.`);
  assert.equal(restored.restored, 1);
  assert.ok(restored.text.includes(EMAIL));
  await engine.deleteMapping(mappingId);
  assert.ok(!(await engine.mappings()).some((m) => m.id === mappingId));

  await document.remove();
  await assert.rejects(document.info(), (error: unknown) => {
    return error instanceof NotFound && error.code === "document_not_found";
  });
});

test("process in one step, in both modes", { skip }, async () => {
  const engine = client();
  const source = documentAt("process.txt");
  const placeholders = await engine.process(source, join(DOCUMENTS, "ts-process.p.txt"), {
    entities: DETERMINISTIC,
  });
  assert.equal(placeholders.verified, true);
  assert.equal(placeholders.report.replaced_by_type.KZ_IIN, 2);
  assert.equal(placeholders.report.human_review, "none");
  const blackout = await engine.process(source, join(DOCUMENTS, "ts-process.b.txt"), {
    entities: DETERMINISTIC,
    mode: "blackout",
  });
  assert.equal(blackout.verified, true);
  assert.ok(!readFileSync(join(DOCUMENTS, "ts-process.b.txt"), "utf8").includes(IIN));
});

test("a document without pages has no areas to paint", { skip }, async () => {
  const document = await client().analyze(documentAt("pages.txt"), { entities: DETERMINISTIC });
  assert.deepEqual(await document.layout(), { pages: [], places: {} });
  const [block] = await document.blocks();
  assert.deepEqual(await document.placesOf([{ block_id: block.id, start: 0, end: 3 }]), [[]]);
  assert.deepEqual(await document.formatting(), {});
  await assert.rejects(document.picture(1), NotFound);
  assert.deepEqual(await document.setAreas([]), []);
  assert.deepEqual(await document.areas(), []);
  await assert.rejects(document.page(1), NotFound);
  const area = { id: crypto.randomUUID(), page: 1, x: 0, y: 0, width: 0.1, height: 0.1 };
  await assert.rejects(
    document.setAreas([area]),
    (error: unknown) => error instanceof BadRequest && error.code === "no_pages",
  );
});

test("errors carry the engine's codes", { skip }, async () => {
  const engine = client();
  await assert.rejects(engine.analyze(join(DOCUMENTS, "ts-missing.txt")), NotFound);
  await assert.rejects(engine.analyze(join(HOME, "api-token")), PathNotAllowed);
  const source = documentAt("errors.txt");
  await assert.rejects(engine.analyze(source, { entities: ["not a type"] }), BadRequest);

  const output = join(DOCUMENTS, "ts-errors.out.txt");
  await engine.process(source, output, { entities: DETERMINISTIC });
  await assert.rejects(
    engine.process(source, output, { entities: DETERMINISTIC }),
    (error: unknown) => error instanceof Conflict && error.code === "output_exists",
  );
  await assert.rejects(
    engine.process(source, join(DOCUMENTS, "ts-errors.b.txt"), {
      entities: DETERMINISTIC,
      mode: "blackout",
      saveMapping: true,
    }),
    (error: unknown) => error instanceof BadRequest && error.code === "mapping_needs_placeholders",
  );

  const document = await engine.analyze(source, { entities: DETERMINISTIC });
  await assert.rejects(
    document.redact(join(DOCUMENTS, "ts-errors.fail.txt"), { pending: "fail" }),
    (error: unknown) => error instanceof PendingReview && !error.message.includes(IIN),
  );
  const decisions = (await document.entities()).map((e) => ({
    entity_id: e.id,
    status: "approved" as const,
    scope: "one" as const,
  }));
  await document.decide(decisions);
  const done = await document.redact(join(DOCUMENTS, "ts-errors.fail.txt"), { pending: "fail" });
  assert.equal(done.written, true);
});

test("a token the engine does not hold is never sent", { skip }, async () => {
  await assert.rejects(nodeClient({ port: PORT, token: "x".repeat(43) }).health(), HandshakeFailed);
});
