// Invented values only.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { DetectedEntity } from "../api/types.ts";
import {
  counts,
  inDocumentOrder,
  matches,
  primary,
  replacementProblem,
  samePlaceholder,
  segments,
  utf16Index,
} from "./model.ts";

let next = 0;
function entity(text: string, value: string, change: Partial<DetectedEntity> = {}): DetectedEntity {
  const start = Array.from(text).length - Array.from(text.slice(text.indexOf(value))).length;
  return {
    id: `e${next++}`,
    entity_type: "PERSON",
    original_text: value,
    block_id: "b1",
    start,
    end: start + Array.from(value).length,
    score: 0.9,
    language: "ru",
    location: {
      block_id: "b1",
      line: null,
      column: null,
      page: null,
      part: null,
      sheet: null,
      cell: null,
      row: null,
      paragraph: null,
      field: null,
    },
    detection_method: "ner",
    recognizer: "test",
    suggested_replacement: "[PERSON_001]",
    status: "pending",
    replacement_override: null,
    conflict: false,
    suggestion: false,
    ...change,
  };
}

test("code points become UTF-16 indexes past characters outside the BMP", () => {
  const text = "😀 Айгерим";
  const at = utf16Index(text);
  assert.equal(at(2), 3);
  assert.equal(text.slice(at(2), at(9)), "Айгерим");
  assert.equal(utf16Index("abc")(5), 3);
});

test("segments cut text at detections and keep plain text whole", () => {
  const text = "Исполнитель: Айгерим Тестова, тел.";
  const person = entity(text, "Айгерим Тестова");
  const pieces = segments(text, [person]);
  assert.deepEqual(
    pieces.map((p) => [p.text, p.entities.length]),
    [
      ["Исполнитель: ", 0],
      ["Айгерим Тестова", 1],
      [", тел.", 0],
    ],
  );
  assert.equal(pieces.map((p) => p.text).join(""), text);
});

test("overlapping detections share the piece they both cover", () => {
  const text = "ТОО Альфа Тестова";
  const org = entity(text, "ТОО Альфа Тестова", { entity_type: "ORGANIZATION" });
  const person = entity(text, "Тестова");
  const pieces = segments(text, [org, person]);
  assert.deepEqual(
    pieces.map((p) => [p.text, p.entities.map((e) => e.entity_type)]),
    [
      ["ТОО Альфа ", ["ORGANIZATION"]],
      ["Тестова", ["ORGANIZATION", "PERSON"]],
    ],
  );
});

test("segments after an emoji land on the right characters", () => {
  const text = "😀😀 Тестова";
  const pieces = segments(text, [entity(text, "Тестова")]);
  assert.equal(pieces[1].text, "Тестова");
});

test("the piece shows what is still to decide, and the narrower of equals", () => {
  const text = "ТОО Альфа Тестова";
  const org = entity(text, "ТОО Альфа Тестова", { status: "approved" });
  const person = entity(text, "Тестова");
  assert.equal(primary([org, person])?.id, person.id);
  const suggestion = entity(text, "Тестова", { suggestion: true });
  assert.equal(primary([suggestion, person])?.id, person.id);
});

test("suggestions are counted apart from the rest", () => {
  const text = "Альфа Бета Гамма";
  const all = [
    entity(text, "Альфа"),
    entity(text, "Бета", { status: "approved" }),
    entity(text, "Гамма", { suggestion: true }),
    entity(text, "Гамма", { suggestion: true, status: "rejected" }),
  ];
  assert.deepEqual(counts(all), { pending: 1, approved: 1, rejected: 1, suggestions: 1 });
  assert.equal(all.filter((e) => matches(e, { tab: "suggestions", type: null, status: null })).length, 2);
  assert.equal(
    all.filter((e) => matches(e, { tab: "found", type: "PERSON", status: "pending" })).length,
    1,
  );
});

test("reading order is by block, then by position", () => {
  const a = entity("x Тестова", "Тестова", { block_id: "b2" });
  const b = entity("Альфа x", "Альфа", { block_id: "b1" });
  const c = entity("x y Бета", "Бета", { block_id: "b1" });
  const blocks = ["b1", "b2"].map((id) => ({
    id,
    kind: "paragraph",
    text: "",
    origin: { page: null, part: null, sheet: null, cell: null, row: null, column: null, table: null, paragraph: null, field: null },
  }));
  assert.deepEqual(inDocumentOrder([a, c, b], blocks).map((e) => e.id), [b.id, c.id, a.id]);
});

test("one placeholder, one replacement: every occurrence of the value goes together", () => {
  const text = "Тестова и Тестова, Иванова";
  const one = entity(text, "Тестова");
  const two = { ...entity(text, "Тестова"), start: 10, end: 17 };
  const other = entity(text, "Иванова", { suggested_replacement: "[PERSON_002]" });
  assert.deepEqual(samePlaceholder([one, two, other], one).map((e) => e.id), [one.id, two.id]);
});

test("a replacement holding the value itself is refused", () => {
  const person = entity("Айгерим Тестова", "Айгерим Тестова");
  assert.equal(replacementProblem("[Клиент]", [person]), null);
  assert.equal(replacementProblem("", [person]), null);
  assert.equal(replacementProblem("см. айгерим  тестова", [person]), "contains_value");
  assert.equal(replacementProblem("[Айгерим]", [person]), "contains_value");
  const phone = entity("тел. +7 701 000 12 34", "+7 701 000 12 34");
  assert.equal(replacementProblem("[ТЕЛ 12]", [phone]), null); // short groups tell nothing
  const org = entity("ТОО «Тестовая Альфа»", "ТОО «Тестовая Альфа»");
  assert.equal(replacementProblem("[ТОО КОМПАНИЯ]", [org]), null);
  assert.equal(replacementProblem("[АЛЬФА]", [org]), "contains_value");
  assert.equal(replacementProblem("[ТЕСТОВАЯ]", [org]), "contains_value");
  assert.equal(replacementProblem("x".repeat(201), [person]), "too_long");
});
