// Invented values only.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { Block } from "../api/types.ts";
import { blocksOf, layout } from "./layout.ts";
import { styled, withPictures } from "./look.ts";

const block = (id: string, about_page = 1): Block => ({
  id, kind: "paragraph", text: id,
  origin: {
    page: null, about_page, part: null, sheet: null, cell: null, row: null, column: null,
    row_span: null, column_span: null, table: null, paragraph: null, field: null,
  },
});

test("pictures stand between the blocks, on their page", () => {
  const blocks = [block("a"), block("b", 2)];
  const shown = withPictures(blocks, {
    pictures: [
      { origin: { about_page: 1 }, before: "b", width: 100, ratio: 0.5 },
      { origin: { about_page: 2 }, shown: false },
    ],
  });
  const parts = layout(shown);
  assert.deepEqual(parts.map((p) => blocksOf(p).map((b) => b.id)), [["a", "picture 1"], ["b", "picture 2"]]);
  assert.deepEqual(shown.map((b) => b.picture?.shown), [undefined, true, undefined, false]);
  assert.equal(withPictures(blocks, {}), blocks);
});

test("a QR code stands under the first picture that shows it, others stay where they were", () => {
  const code = (id: string, part: string): Block => ({
    ...block(id), kind: "code", origin: { ...block(id).origin, about_page: null, part },
  });
  const blocks = [block("a"), block("b", 2), code("one", "1.png"), code("two", "1.png"), code("else", "2.png")];
  const inCell = { about_page: 1, table: "1", row: 1, column: 2 };
  const shown = withPictures(blocks, {
    pictures: [
      { origin: inCell, part: "1.png", before: "b" },
      { origin: { about_page: 2 }, part: "1.png" },
    ],
  });
  assert.deepEqual(shown.map((b) => b.id), ["a", "picture 1", "one", "two", "b", "else", "picture 2"]);
  const { about_page, table, row, column, part } = shown[2].origin;
  assert.deepEqual([about_page, table, row, column, part], [1, "1", 1, 2, "1.png"]);
});

test("a picture is never wider than its column", () => {
  const width = (points?: number) =>
    withPictures([], { pictures: [{ origin: {}, width: points }] })[0].picture!.width;
  assert.deepEqual([width(5000), width(100), width(1), width()], [460, 100, 24, 460]);
});

test("text is cut where its look changes, by characters and not UTF-16 units", () => {
  const text = "😀 one two";
  const spans = [
    { start: 2, end: 5, bold: true },
    { start: 5, end: 9, bold: true, italic: true },
  ];
  assert.deepEqual(styled(text, 0, text.length, spans), [
    { text: "😀 ", style: "" },
    { text: "one", style: "bold" },
    { text: " two", style: "bold italic" },
  ]);
  // A piece of it: the same words in the same look.
  assert.deepEqual(styled(text, 4, 8, spans), [
    { text: "ne", style: "bold" },
    { text: " t", style: "bold italic" },
  ]);
  assert.deepEqual(styled(text, 0, 2), [{ text: "😀", style: "" }]);
});
