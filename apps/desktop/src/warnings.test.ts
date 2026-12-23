import assert from "node:assert/strict";
import { test } from "node:test";

import { WARNINGS, warningText } from "./warnings.ts";

test("counts and pages are worded in", () => {
  assert.equal(
    warningText({ code: "xlsx_hidden_sheets", message: "m", count: 2 }),
    "Скрытые листы (2) проверены и обезличены как обычные и остаются скрытыми.",
  );
  assert.match(warningText({ code: "pdf_scanned_pages", message: "m", pages: [3] }), /^Сканы без текстового слоя на странице 3:/);
  const many = warningText({
    code: "pdf_layout_changed",
    message: "m",
    pages: Array.from({ length: 12 }, (_, i) => i + 1),
  });
  assert.match(many, /страницах 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, …/);
});

test("without a count the text still reads", () => {
  assert.equal(
    warningText({ code: "xlsx_hidden_sheets", message: "m" }),
    "Скрытые листы проверены и обезличены как обычные и остаются скрытыми.",
  );
  assert.match(warningText({ code: "pdf_scanned_pages", message: "m" }), /некоторых страницах/);
});

test("an unknown code falls back to the engine's message", () => {
  assert.equal(warningText({ code: "something_new", message: "Engine text." }), "Engine text.");
});

test("no text is empty or English", () => {
  for (const [code, text] of Object.entries(WARNINGS)) {
    const worded = text({ code, message: "", count: 1, pages: [1] });
    assert.ok(/[а-яё]/i.test(worded), code);
    assert.ok(!/undefined|null/.test(worded), code);
  }
});
