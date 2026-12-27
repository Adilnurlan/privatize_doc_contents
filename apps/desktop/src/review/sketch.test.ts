// Invented values only.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { Block, BlockOrigin } from "../api/types.ts";
import { layout } from "./layout.ts";
import { HEIGHT, sketch } from "./sketch.ts";

const block = (id: string, text: string, origin: Partial<BlockOrigin> = {}): Block => ({
  id,
  kind: origin.table ? "table_cell" : "paragraph",
  text,
  origin: {
    page: null, about_page: 1, part: null, sheet: null, cell: null, row: null, column: null,
    row_span: null, column_span: null, table: null, paragraph: null, field: null, ...origin,
  },
});
const bars = (path: string) =>
  [...path.matchAll(/M([\d.]+) ([\d.]+)h([\d.]+)v([\d.]+)/g)].map((m) => m.slice(1).map(Number));
const draw = (blocks: Block[], hidden: Record<string, [number, number][]> = {}) =>
  sketch(layout(blocks)[0], (b) => hidden[b.id] ?? []);

test("a long paragraph takes several lines, the last one shorter", () => {
  const lines = bars(draw([block("a", "x".repeat(200))]).words);
  assert.deepEqual(lines.map(([, , width]) => width), [80, 80, 21.82]);
  assert.ok(lines[0][1] < lines[1][1] && lines[1][1] < lines[2][1]);
});

test("what is hidden stands where its words are, over a line's end too", () => {
  const found = bars(draw([block("a", "x".repeat(200))], { a: [[80, 96]] }).found);
  assert.equal(found.length, 2);
  assert.ok(found[0][0] > 80 && found[1][0] === 10 && found[1][1] > found[0][1]);
});

test("cells of a row stand side by side", () => {
  const cell = (row: number, column: number) => block(`${row}:${column}`, "word", { table: "t", row, column });
  const { words, grid } = draw([cell(1, 1), cell(1, 2), cell(2, 1)]);
  const [first, second, below] = bars(words);
  assert.ok(first[1] === second[1] && first[0] < second[0]);
  assert.ok(below[1] > first[1] && below[0] === first[0]);
  assert.ok(bars(grid).length > 0);
});

test("a page with more than fits is drawn closer, not longer", () => {
  const { words } = draw(Array.from({ length: 300 }, (_, i) => block(`${i}`, "word")));
  assert.ok(bars(words).every(([, y, , height]) => y + height <= HEIGHT));
});
