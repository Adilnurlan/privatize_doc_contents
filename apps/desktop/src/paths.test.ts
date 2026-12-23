import assert from "node:assert/strict";
import { test } from "node:test";

import { extension, fileName, suggestedOutput } from "./paths.ts";

test("names and extensions", () => {
  assert.equal(fileName("/Users/x/Документы/Договор.DOCX"), "Договор.DOCX");
  assert.equal(fileName("C:\\docs\\a.pdf"), "a.pdf");
  assert.equal(extension("/a/b/Договор.DOCX"), "docx");
  assert.equal(extension("/a/b/.hidden"), "");
  assert.equal(extension("/a/b/README"), "");
});

test("the output is suggested next to the source", () => {
  assert.equal(suggestedOutput("/Users/x/Договор.pdf"), "/Users/x/Договор.anonymized.pdf");
  assert.equal(suggestedOutput("/Users/x/a.b.xlsx"), "/Users/x/a.b.anonymized.xlsx");
  assert.equal(suggestedOutput("/Users/x/notes"), "/Users/x/notes.anonymized");
});
