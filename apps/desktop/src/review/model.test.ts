// Invented values only.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { Block, DetectedEntity } from "../api/types.ts";
import {
  afterPieces,
  counts,
  flowing,
  inDocumentOrder,
  categoryFor,
  occurrences,
  short,
  primary,
  replacementProblem,
  samePlaceholder,
  segments,
  utf16Index,
  valueGroups,
  wholeWords,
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
    whole_text: null,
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
});

test("reading order is by block, then by position", () => {
  const a = entity("x Тестова", "Тестова", { block_id: "b2" });
  const b = entity("Альфа x", "Альфа", { block_id: "b1" });
  const c = entity("x y Бета", "Бета", { block_id: "b1" });
  const blocks = ["b1", "b2"].map((id) => ({
    id,
    kind: "paragraph",
    text: "",
    origin: { page: null, about_page: null, part: null, sheet: null, cell: null, row: null, column: null, row_span: null, column_span: null, table: null, paragraph: null, field: null },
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

function block(id: string, text: string, origin: Partial<Block["origin"]> = {}): Block {
  return {
    id,
    kind: "paragraph",
    text,
    origin: {
      page: null, about_page: null, part: null, sheet: null, cell: null, row: null,
      column: null, row_span: null, column_span: null, table: null, paragraph: null, field: null, ...origin,
    },
  };
}

test("a value is one row, whatever its spellings and however often it occurs", () => {
  const text = "Пётр Примеров, Петра Примерова, Тестова";
  const groups = valueGroups([
    entity(text, "Тестова", { suggested_replacement: "[PERSON_002]" }),
    entity(text, "Петра Примерова"),
    entity(text, "Пётр Примеров"),
    entity(text, "Пётр Примеров"),
  ]);
  assert.deepEqual(groups.map((g) => [g.label, g.entities.length, g.hidden, g.doubt]), [
    ["Пётр Примеров", 3, "all", null],
    ["Тестова", 1, "all", null],
  ]);
  assert.deepEqual(groups[0].variants, ["Петра Примерова"]);
});

test("an organization is shown by its fullest form", () => {
  const text = "ТОО «Альфа», Альфа";
  const org = { entity_type: "ORGANIZATION", suggested_replacement: "[ORGANIZATION_001]" };
  const [group] = valueGroups([
    entity(text, "Альфа", org),
    entity(text, "Альфа", org),
    entity(text, "ТОО «Альфа»", org),
  ]);
  assert.equal(group.label, "ТОО «Альфа»");
});

test("what is hidden, what is not, and what a person should look at", () => {
  const text = "Альфа";
  const group = (change: Partial<DetectedEntity>) => valueGroups([entity(text, "Альфа", change)])[0];
  const state = (change: Partial<DetectedEntity>) => [group(change).hidden, group(change).doubt];
  assert.deepEqual(state({}), ["all", null]);
  assert.deepEqual(state({ status: "rejected" }), ["none", null]);
  assert.deepEqual(state({ score: 0.4 }), ["all", "low"]);
  assert.deepEqual(state({ conflict: true }), ["all", "conflict"]);
  // Kept until approved, as the export does.
  assert.deepEqual(state({ suggestion: true }), ["none", "suggestion"]);
  assert.deepEqual(state({ suggestion: true, status: "approved" }), ["all", null]);
  assert.deepEqual(state({ score: 0.4, status: "approved" }), ["all", null]);
  const some = valueGroups([entity(text, "Альфа"), entity(text, "Альфа", { status: "rejected" })]);
  assert.equal(some[0].hidden, "some");
});

test("one good detection makes a value sure", () => {
  const groups = valueGroups([
    entity("Альфа", "Альфа", { score: 0.4 }),
    entity("Альфа", "Альфа", { score: 0.9 }),
  ]);
  assert.equal(groups[0].doubt, null);
});

test("a suggestion is a question of its own, also for a value found elsewhere", () => {
  const groups = valueGroups([entity("Альфа", "Альфа"), entity("Альфа", "Альфа", { suggestion: true })]);
  assert.equal(groups.length, 2);
});

test("the text after: hidden values replaced, the rest left as it is", () => {
  const text = "😀 Тестова и Альфа";
  const person = entity(text, "Тестова");
  const kept = entity(text, "Альфа", { suggestion: true });
  const after = (mode: "placeholder" | "blackout", ...list: DetectedEntity[]) =>
    afterPieces(text, list, mode).map((p) => p.text).join("");
  assert.equal(after("placeholder", person, kept), "😀 [PERSON_001] и Альфа");
  assert.equal(after("blackout", person, kept), "😀 █████ и Альфа");
  assert.equal(after("placeholder", { ...person, status: "rejected" }, kept), text);
  assert.equal(after("placeholder", { ...person, replacement_override: "[КЛИЕНТ]" }), "😀 [КЛИЕНТ] и Альфа");
  for (const piece of afterPieces(text, [person], "placeholder")) {
    if (piece.entity === null) assert.equal(text.slice(piece.start, piece.end), piece.text);
  }
});

test("overlapping hidden values become one replacement, the stronger one's", () => {
  const text = "ТОО Альфа Тестова, тел.";
  const org = entity(text, "ТОО Альфа Тестова", {
    entity_type: "ORGANIZATION",
    suggested_replacement: "[ORGANIZATION_001]",
    detection_method: "context",
  });
  const person = entity(text, "Тестова");
  const pieces = afterPieces(text, [person, org], "placeholder");
  assert.deepEqual(pieces.map((p) => p.text), ["[ORGANIZATION_001]", ", тел."]);
});

test("line ends inside a paragraph flow; short lines keep theirs", () => {
  const text = "Исполнитель оказывает услуги в\nсроки, указанные в договоре и\nв плане.\nДиректор";
  const flowed = flowing(text);
  assert.equal(
    flowed,
    "Исполнитель оказывает услуги в сроки, указанные в договоре и в плане.\nДиректор",
  );
  assert.equal(flowed.length, text.length);
  assert.equal(flowing("одна строка"), "одна строка");
});

test("a selection grows to whole words and loses the spaces around it", () => {
  const text = "ведёт Сауле Тестова, инженер";
  const cut = (a: number, b: number) => text.slice(...wholeWords(text, a, b));
  assert.equal(cut(5, 20), "Сауле Тестова,");
  assert.equal(cut(8, 15), "Сауле Тестова");
  assert.deepEqual(wholeWords(text, 5, 6), [6, 6]);
});

test("a value broken over a line is shown whole", () => {
  const text = "ТОО «Береке-Авто», ТОО «Береке-\nАвто», Сапа-\nров, Анна\nСапарова";
  const label = (value: string, change: Partial<DetectedEntity> = {}) => valueGroups([entity(text, value, change)])[0].label;
  assert.equal(label("«Береке-\nАвто»"), "«Береке-Авто»");
  assert.equal(label("Сапа-\nров", { whole_text: "Сапаров" }), "Сапаров");
  assert.equal(label("Анна\nСапарова"), "Анна Сапарова");
  // A piece of a value over two blocks is shown as it stands.
  assert.equal(label("ТОО «Береке-Авто»", { whole_text: "ТОО «Береке-Авто» и Ко" }), "ТОО «Береке-Авто»");
  const both = ["ТОО «Береке-Авто»", "ТОО «Береке-\nАвто»"].map((v) =>
    entity(text, v, { entity_type: "ORGANIZATION", suggested_replacement: "[ORGANIZATION_001]" }),
  );
  assert.deepEqual(valueGroups(both).map((g) => [g.label, g.variants]), [["ТОО «Береке-Авто»", []]]);
});

test("occurrences are counted as whole words, over line ends too", () => {
  const blocks = [block("b1", "Сауле Тестова. Сауле\nТестова"), block("b2", "Сауле Тестовая, сауле тестова")];
  assert.equal(occurrences(blocks, "Сауле  Тестова", "PERSON"), 2);
  assert.equal(occurrences(blocks, "(нет)", "PERSON"), 0);
  assert.equal(occurrences(blocks, "  ", "PERSON"), 0);
});

test("a word broken over a line after a hyphen is counted, as the engine hides it", () => {
  const blocks = [block("b1", "Береке-Авто, Береке-\nАвто, Бере-\n ке-Авто, Береке -\nАвто, Береке-Авто-\nСервис")];
  // The last one goes on, but its first line ends in a whole word.
  assert.equal(occurrences(blocks, "Береке-Авто", "ORGANIZATION"), 4);
  assert.equal(occurrences(blocks, "берекеавто", "OTHER"), 1);
  assert.equal(occurrences(blocks, "Сервис", "OTHER"), 1);
  const numbers = [block("b1", "701-\n123")];
  assert.equal(occurrences(numbers, "701-123", "OTHER"), 1);
  assert.equal(occurrences(numbers, "701123", "OTHER"), 0);
  for (const word of ["с", "-", "Береке-Авто, ", "а "]) {
    const passage = word.repeat(5000).slice(0, 5000).trim();
    assert.equal(occurrences([block("b1", passage)], passage, "OTHER"), 1);
  }
});

test("other text is counted in any case and against the next sentence", () => {
  const blocks = [block("b1", "СРОК оплаты: пять дней.Срок оплаты прежний. Сроки иные.")];
  assert.equal(occurrences(blocks, "Срок оплаты", "OTHER"), 2);
  assert.equal(occurrences(blocks, "Срок оплаты", "PERSON"), 1);
  assert.equal(occurrences(blocks, "пять дней.", "OTHER"), 1);
  assert.equal(occurrences(blocks, "Срок", "OTHER"), 2);
});

test("a long selection is offered as other text, and shown cut", () => {
  assert.equal(categoryFor("Сауле Тестова", "PERSON"), "PERSON");
  assert.equal(categoryFor("слово ".repeat(20), "PERSON"), "OTHER");
  assert.equal(short("коротко"), "коротко");
  assert.equal(short("слово ".repeat(20), 12), "слово слово…");
});

test("a QR code is hidden whole or not at all", () => {
  const text = "https://example.kz/?iin=900101300126&n=7";
  const inside = entity(text, "900101300126", { entity_type: "KZ_IIN" });
  const shown = (list: DetectedEntity[]) =>
    afterPieces(text, list, "placeholder", true).map((p) => [p.text, p.end, p.entity?.id]);
  assert.deepEqual(shown([inside]), [["█████", text.length, inside.id]]);
  assert.deepEqual(shown([{ ...inside, status: "rejected" }]), [[text, text.length, undefined]]);
  assert.deepEqual(shown([]), [[text, text.length, undefined]]);
});

test("a QR code that could not be read is to be looked at", () => {
  const unread = entity("QR 1", "QR 1", { entity_type: "QR_CODE", recognizer: "qr_code_unread", score: 0.5 });
  assert.equal(valueGroups([unread])[0].doubt, "unread");
  assert.equal(valueGroups([{ ...unread, status: "approved" }])[0].doubt, null);
});
