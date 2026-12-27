// Invented values only.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { Block, BlockOrigin } from "../api/types.ts";
import { blocksOf, chunkOfBlocks, layout, lettersOf, type Part, type Table } from "./layout.ts";

const NOWHERE: BlockOrigin = {
  page: null,
  about_page: null,
  part: null,
  sheet: null,
  cell: null,
  row: null,
  column: null,
  row_span: null,
  column_span: null,
  table: null,
  paragraph: null,
  field: null,
};
const block = (id: string, origin: Partial<BlockOrigin> = {}, text = id, kind = "paragraph"): Block => ({
  id,
  kind,
  text,
  origin: { ...NOWHERE, ...origin },
});
const cell = (row: number, column: number, origin: Partial<BlockOrigin> = {}, text = `${row}:${column}`) =>
  block(`${origin.table ?? origin.sheet ?? ""}${row}:${column}`, { row, column, ...origin }, text, "table_cell");

function tables(parts: Part[]): Table[] {
  return parts.flatMap((p) => p.pieces).flatMap((p) => (p.kind === "table" ? [p.table] : []));
}
const rowsOf = (table: Table) => [...(table.head ? [table.head] : []), ...table.chunks.flatMap((c) => c.items)];
const shape = (table: Table) =>
  rowsOf(table).map((r) => [r.number, ...r.cells.map((c) => [c.at, c.columns, c.rows])]);

test("pages follow each other; the rest has no page", () => {
  const parts = layout([block("a", { page: 1 }), block("b", { page: 1 }), block("c", { page: 2 }), block("d")]);
  assert.deepEqual(parts.map((p) => p.page), [1, 2, null]);
});

test("pages that are only about right say so, and cut a table between its rows", () => {
  const at = (row: number, about_page: number) => cell(row, 1, { table: "t1", about_page });
  const parts = layout([block("a", { about_page: 1 }), at(1, 1), at(2, 2), at(3, 2), block("c")]);
  assert.deepEqual(parts.map((p) => [p.page, p.about]), [[1, true], [2, true], [null, false]]);
  assert.deepEqual(tables(parts).map((t) => rowsOf(t).map((r) => r.number)), [[1], [2, 3]]);
  assert.deepEqual(parts.map((p) => blocksOf(p).length), [2, 2, 1]);
});

test("a table between paragraphs is put back together", () => {
  const t = { table: "t1" };
  const [part] = layout([block("a"), cell(1, 1, t), cell(1, 2, t), cell(2, 2, t), block("b")]);
  assert.deepEqual(part.pieces.map((p) => p.kind), ["text", "table", "text"]);
  assert.deepEqual(shape(tables([part])[0]), [[1, [0, 1, 1], [1, 1, 1]], [2, [1, 1, 1]]]);
});

test("rows and columns without text stay in a table of a text", () => {
  const t = { table: "t1" };
  const [table] = tables(layout([cell(1, 1, t), cell(4, 3, t)]));
  assert.equal(table.columns.length, 3);
  assert.deepEqual(rowsOf(table).map((r) => [r.number, r.cells.length]), [[1, 1], [2, 0], [3, 0], [4, 1]]);
});

test("several paragraphs of one cell stay together, two tables apart", () => {
  const first = cell(1, 1, { table: "t1" });
  const parts = layout([first, { ...first, id: "second" }, cell(1, 1, { table: "t2" })]);
  assert.deepEqual(tables(parts).map((t) => rowsOf(t)[0].cells[0].blocks.length), [2, 1]);
});

test("merged cells take their columns and rows, never those of another text", () => {
  const t = { table: "t1" };
  const merged = (row: number, column: number, row_span: number, column_span: number) =>
    cell(row, column, { ...t, row_span, column_span });
  const [table] = tables(
    layout([merged(1, 1, 1, 3), merged(2, 1, 3, 1), cell(2, 2, t), cell(3, 2, t), cell(4, 1, t), cell(4, 2, t)]),
  );
  assert.deepEqual(shape(table), [
    [1, [0, 3, 1]],
    [2, [0, 1, 2], [1, 1, 1]], // the fourth row has a text of its own there
    [3, [1, 1, 1]],
    [4, [0, 1, 1], [1, 1, 1]],
  ]);
});

test("a sheet: its name first, only used rows and columns, comments after the cells", () => {
  const s = { sheet: "Лист" };
  const parts = layout([
    block("name1", { ...s, field: "sheet name" }),
    block("name2", { sheet: "Второй", field: "hidden sheet name" }),
    cell(1, 1, { ...s, column_span: 16384 }),
    cell(900, 28, s),
    block("f", { ...s, row: 900, column: 28, field: "formula" }, "=A1", "field_code"),
    cell(900, 30, s),
    block("note", { ...s, row: 1, column: 1, field: "comment" }, "note", "comment"),
    cell(1, 1, { sheet: "Второй" }),
  ]);
  assert.deepEqual(parts.map((p) => [p.sheet, p.hidden]), [["Лист", false], ["Второй", true]]);
  assert.deepEqual(parts[0].pieces.map((p) => p.kind), ["text", "table", "text"]);
  const [table] = tables(parts);
  assert.deepEqual(table.columns.map((c) => c.letters), ["A", "AB", "AD"]);
  assert.deepEqual(shape(table), [[1, [0, 3, 1]], [900, [1, 1, 1], [2, 1, 1]]]);
  assert.deepEqual(rowsOf(table)[1].cells[0].blocks.map((b) => b.id), ["Лист900:28", "f"]);
});

test("a long table is cut into chunks, its short first row stays apart", () => {
  const cells = Array.from({ length: 1000 }, (_, i) => [cell(i + 1, 1), cell(i + 1, 2)]).flat();
  const parts = layout(cells);
  const [table] = tables(parts);
  assert.equal(table.head?.number, 1);
  assert.equal(table.chunks.length, 25);
  assert.ok(table.chunks.every((c) => c.items.length <= 40 && c.height > 0));
  assert.deepEqual(rowsOf(table).map((r) => r.number), Array.from({ length: 1000 }, (_, i) => i + 1));
  const chunkOf = chunkOfBlocks(parts);
  assert.equal(chunkOf.size, 2000);
  assert.equal(chunkOf.get("1:1"), null);
  assert.equal(chunkOf.get("41:1"), table.chunks[0].key);
  assert.equal(chunkOf.get("42:1"), table.chunks[1].key);
});

test("a chunk does not end inside a merged cell", () => {
  const t = { table: "t1" };
  const cells = Array.from({ length: 60 }, (_, i) => cell(i + 1, 2, t));
  const [table] = tables(layout([...cells.slice(0, 35), cell(36, 1, { ...t, row_span: 10 }), ...cells.slice(35)]));
  const sizes = table.chunks.map((c) => c.items.length);
  assert.equal(sizes[0], 45);
  assert.equal(sizes.reduce((a, b) => a + b, 0), 60);
});

test("only what was found: such rows with the first one, such paragraphs", () => {
  const t = { table: "t1" };
  const blocks = [block("a"), block("b"), ...[1, 2, 3, 4].map((r) => cell(r, 1, t)), cell(1, 1, { table: "t2" })];
  const parts = layout(blocks, { found: (id) => id === "b" || id === "t13:1" });
  assert.deepEqual([...chunkOfBlocks(parts).keys()], ["b", "t11:1", "t13:1"]);
  assert.deepEqual(layout(blocks, { found: () => false }), []);
});

test("a long text is cut by its length", () => {
  const parts = layout(Array.from({ length: 10 }, (_, i) => block(`${i}`, {}, "слово ".repeat(400))));
  assert.deepEqual(parts[0].pieces.map((p) => p.kind === "text" && p.chunks.length), [5]);
});

test("a column has room for its longest text or replacement, within limits", () => {
  const [table] = tables(
    layout([cell(1, 1, {}, "да"), cell(1, 2, {}, "x".repeat(20)), cell(1, 3, {}, "x".repeat(900)), cell(1, 4, {}, "Ян")], {
      longest: (id) => (id === "1:4" ? 20 : 0),
    }),
  );
  const [short, long, longest, replaced] = table.columns.map((c) => c.least);
  assert.ok(short < long && long < longest && longest <= 300);
  assert.equal(replaced, long);
});

test("the letters of columns", () => {
  assert.deepEqual([1, 26, 27, 52, 703, 16384].map(lettersOf), ["A", "Z", "AA", "AZ", "AAA", "XFD"]);
});
