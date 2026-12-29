// Invented values only.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { Block, DetectedEntity, PageArea } from "../api/types.ts";
import { cutAtHits, excerpt, hitsByBlock, hitStates, search, searchText, spansOf } from "./search.ts";

const block = (id: string, text: string, kind: Block["kind"] = "paragraph") =>
  ({ id, text, kind, origin: {} }) as unknown as Block;
const inside = (...texts: string[]) => searchText(texts.map((text, i) => block(`b${i}`, text)));
const found = (query: string, ...texts: string[]) => {
  const all = inside(...texts);
  return search(all, query).hits.map((hit) =>
    hit.map((p) => all.blocks.find((b) => b.id === p.block)!.text.slice(p.start, p.end)).join("|"),
  );
};
const hiding = (text: string, value: string, change: Partial<DetectedEntity> = {}) =>
  ({
    block_id: "b0",
    start: Array.from(text.slice(0, text.indexOf(value))).length,
    end: Array.from(text.slice(0, text.indexOf(value) + value.length)).length,
    status: "pending",
    suggestion: false,
    ...change,
  }) as DetectedEntity;

test("parts of words are found in any case, in reading order", () => {
  assert.deepEqual(found("автомобил", "Автомобиль и автомобили", "АВТОМОБИЛЬ"), ["Автомобил", "автомобил", "АВТОМОБИЛ"]);
  assert.deepEqual(found("әлия", "Серікбаева ӘЛИЯ"), ["ӘЛИЯ"]);
  assert.deepEqual(found("нет", "Ничего"), []);
});

test("one letter, or none, finds nothing", () => {
  assert.deepEqual(found("а", "а а а"), []);
  assert.deepEqual(found("  ", "а  а"), []);
  assert.deepEqual(found(" аб ", "абв"), ["аб"]);
});

test("a text that is there is never missed for how it is written", () => {
  assert.deepEqual(found("Семенов", "Семёнов и Семенов"), ["Семёнов", "Семенов"]);
  assert.deepEqual(found("семёнов", "СЕМЕНОВ"), ["СЕМЕНОВ"]);
  assert.deepEqual(found("Береке-Авто", "Береке‑Авто, Береке — Авто, Береке–Авто"), ["Береке‑Авто", "Береке–Авто"]);
  assert.deepEqual(found('"Береке"', "«Береке» и “Береке”"), ["«Береке»", "“Береке”"]);
  assert.deepEqual(found("ул. Абая 10", "ул.\u00a0Абая\n10"), ["ул.\u00a0Абая\n10"]);
  assert.deepEqual(found("Сапаров", "Сапа-\nров, Сапа\u00adров, Сапа\u00ad\nров"), ["Сапа-\nров", "Сапа\u00adров", "Сапа\u00ad\nров"]);
  assert.deepEqual(found("Береке-Авто", "Береке-\nАвто"), ["Береке-\nАвто"]); // the hyphen is its own
  assert.deepEqual(found("O'Brien", "O’Brien"), ["O’Brien"]);
});

test("signs of regular expressions are only signs", () => {
  assert.deepEqual(found("a.b", "a.b axb"), ["a.b"]);
  assert.deepEqual(found("(1+1)*[2]", "(1+1)*[2]"), ["(1+1)*[2]"]);
  assert.deepEqual(found("\\d{2}/^$|?", "\\d{2}/^$|? 12"), ["\\d{2}/^$|?"]);
});

test("a passage as long as the field takes is found", () => {
  for (const word of ["с", "ё", "-", "«", "Береке-Авто, ", "\\", "а "]) {
    const passage = word.repeat(5000).slice(0, 5000).trim();
    assert.deepEqual(found(passage, `Вот: ${passage}`), [passage]);
  }
});

test("a phrase that goes on in the next block is one place of two pieces", () => {
  assert.deepEqual(found("Береке Авто", "мастер Береке", "Авто приехал"), ["Береке|Авто"]);
  assert.deepEqual(found("Береке Авто", "Береке", "", "Авто"), ["Береке|Авто"]);
  // The end of a block is a space, not nothing.
  assert.deepEqual(found("БерекеАвто", "Береке", "Авто"), []);
});

test("so many places are not looked at one by one", () => {
  const all = inside("аб ".repeat(5));
  assert.deepEqual([search(all, "аб", 5).hits.length, search(all, "аб", 5).more], [5, false]);
  assert.deepEqual([search(all, "аб", 4).hits.length, search(all, "аб", 4).more], [4, true]);
});

test("a block is cut at its hits, and each cut keeps its place", () => {
  const { hits } = search(inside("аб вг аб"), "аб");
  const own = hitsByBlock(hits).get("b0")!;
  assert.deepEqual(own, [{ index: 0, start: 0, end: 2 }, { index: 1, start: 6, end: 8 }]);
  assert.deepEqual(cutAtHits(0, 8, own), [
    { start: 0, end: 2, hit: 0 }, { start: 2, end: 6, hit: null }, { start: 6, end: 8, hit: 1 },
  ]);
  // A piece of the block that starts and ends inside hits.
  assert.deepEqual(cutAtHits(1, 7, own), [
    { start: 1, end: 2, hit: 0 }, { start: 2, end: 6, hit: null }, { start: 6, end: 7, hit: 1 },
  ]);
  assert.deepEqual(cutAtHits(3, 5, own), [{ start: 3, end: 5, hit: null }]);
});

test("each place says what becomes of it in the file", () => {
  const text = "😀 «Береке-Авто», мастер Тимур Примеров, Береке";
  const all = inside(text);
  const states = (query: string, entities: DetectedEntity[]) => hitStates(search(all, query).hits, all.blocks, entities);
  const firm = hiding(text, "Береке-Авто");
  assert.deepEqual(states("Береке", [firm]), ["hidden", "kept"]);
  assert.deepEqual(states("«Береке-Авто»", [firm]), ["hidden"]); // the quotes stay, and say nothing
  assert.deepEqual(states("Тимур Примеров", [hiding(text, "Примеров")]), ["partly"]);
  assert.deepEqual(states("Береке-Авто", [{ ...firm, status: "rejected" }]), ["kept"]);
  assert.deepEqual(states("Береке-Авто", [{ ...firm, suggestion: true }]), ["kept"]); // only suggested
  assert.deepEqual(states("», ", [firm]), ["kept"]);
});

test("a QR code goes whole when anything in it is hidden", () => {
  const code = [block("b0", "https://example.kz/id/77", "code")];
  const { hits } = search(searchText(code), "https");
  assert.deepEqual(hitStates(hits, code, [hiding(code[0].text, "77")]), ["hidden"]);
  assert.deepEqual(hitStates(hits, code, []), ["kept"]);
});

test("a painted area hides what is under it, whole lines only", () => {
  const all = inside("Тимур");
  const { hits } = search(all, "Тимур");
  const place = { page: 2, x: 0.2, y: 0.5, width: 0.1, height: 0.02 };
  const area = (change: Partial<PageArea>): PageArea => ({ id: "a", page: 2, x: 0.1, y: 0.503, width: 0.4, height: 0.014, ...change });
  const state = (...areas: PageArea[]) => hitStates(hits, all.blocks, [], areas, [[place]])[0];
  assert.equal(state(area({})), "hidden");
  assert.equal(state(area({ page: null })), "hidden");
  assert.equal(state(area({ page: 1 })), "kept");
  assert.equal(state(area({ width: 0.15 })), "kept"); // half of the word
  assert.equal(state(area({ y: 0.512 })), "kept");
  // Where it is on the page is not known: not said to be hidden.
  assert.deepEqual(hitStates(hits, all.blocks, [], [area({ page: null })], [[]]), ["kept"]);
});

test("an excerpt is cut between words and has no line ends", () => {
  const text = "Замечания: царапина на заднем бампере, осмотр\nпроводил мастер Тимур из сервиса Береке, что на улице Садовой, в марте.";
  const all = inside(text);
  assert.deepEqual(excerpt(all, search(all, "Тимур").hits[0]), {
    before: "…осмотр проводил мастер ",
    match: "Тимур",
    after: " из сервиса Береке, что на улице…",
  });
  const short = inside("мастер Тимур приехал");
  assert.deepEqual(excerpt(short, search(short, "тимур").hits[0]), { before: "мастер ", match: "Тимур", after: " приехал" });
  const over = inside("сервис Береке", "Авто приехал");
  assert.deepEqual(excerpt(over, search(over, "Береке Авто").hits[0]), { before: "сервис ", match: "Береке Авто", after: " приехал" });
  const long = inside(`${"ж".repeat(50)}Тимур${"ж".repeat(50)}`);
  assert.deepEqual(excerpt(long, search(long, "Тимур").hits[0]), { before: `…${"ж".repeat(24)}`, match: "Тимур", after: `${"ж".repeat(36)}…` });
});

test("the engine is asked in code points", () => {
  const all = inside("😀😀 Тимур", "и Тимур");
  assert.deepEqual(spansOf(search(all, "Тимур").hits, all.blocks), [
    { hit: 0, span: { block_id: "b0", start: 3, end: 8 } },
    { hit: 1, span: { block_id: "b1", start: 2, end: 7 } },
  ]);
});
