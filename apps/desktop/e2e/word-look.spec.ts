import { execFileSync } from "node:child_process";
import { rmSync } from "node:fs";
import { join } from "node:path";

import type { Locator } from "@playwright/test";

import { DOCUMENTS, OUTPUT, REPOSITORY } from "./environment";
import { expect, test, type App } from "./fixtures";

async function review(app: App, name: string, code: string) {
  const path = join(DOCUMENTS, name);
  execFileSync(join(REPOSITORY, ".venv", "bin", "python"), ["-c", code, path], { cwd: REPOSITORY });
  const card = await app.analyzed(path, name);
  await card.getByRole("button", { name: "Перейти к проверке" }).click();
  await expect(app.page.getByTestId("document-text")).toBeVisible();
}

const css = (element: Locator, name: string) =>
  element.evaluate((e, property) => getComputedStyle(e).getPropertyValue(property), name);

test("a Word file is shown with its headings, lists and bold text, before and after", async ({ app }) => {
  await review(app, "look.docx", WORD);
  const text = app.page.getByTestId("document-text");
  for (const side of [".b", ".a"]) {
    const block = (words: string) => text.locator(`${side}.text`, { hasText: words });
    expect(parseFloat(await css(block("Договор услуг"), "font-size"))).toBeGreaterThan(
      parseFloat(await css(block("Обычный текст"), "font-size")),
    );
    expect(await css(block("Договор услуг"), "text-align")).toBe("center");
    await expect(block("Предмет договора")).toHaveAttribute("data-label", "1.");
    await expect(block("Сроки работ")).toHaveAttribute("data-label", "2.");
    expect(await css(block("Обычный текст").getByText("важное слово"), "font-weight")).toBe("700");
  }

  // Text selected over a change of look, with a number before it, is taken as it stands.
  await app.page.evaluate(() => {
    const block = [...document.querySelectorAll(".b.text")].find((e) => e.textContent!.includes("важное"))!;
    const [bold] = [...block.querySelectorAll(".bold")];
    const range = document.createRange();
    range.setStart(bold.firstChild!, 7); // "слово"
    range.setEnd(bold.nextSibling!, 5); // " и ещ"
    getSelection()!.removeAllRanges();
    getSelection()!.addRange(range);
    block.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  });
  await expect(app.page.getByTestId("picked-value")).toHaveText("слово и ещё");
});

test("a picture in a Word file is shown, after as the file will have it", async ({ app }) => {
  // These tests run without OCR (playwright.config.ts): what it would have read is put in
  // the engine's answers, and the picture it would have painted over is marked.
  const added = { id: "read", block_id: "read", start: 4, end: 16, original_text: "900101300126" };
  await app.page.route(/\/documents\/[^/]+\/(blocks|entities)$/, async (route) => {
    const response = await route.fetch();
    const { blocks, entities } = await response.json();
    const [first] = blocks ?? entities;
    const read = { id: "read", kind: "image_text", text: "IIN 900101300126" };
    const origin = { ...first.origin, field: null, part: "word/media/image1.png" };
    const json = blocks
      ? { blocks: [...blocks, { ...read, origin }] }
      : { entities: [...entities, { ...first, ...added, entity_type: "KZ_IIN", suggested_replacement: "[KZ_IIN_001]" }] };
    await route.fulfill({ response, json });
  });
  const asked: string[] = [];
  await app.page.route(/\/pictures\/1\?.*after=/, async (route) => {
    asked.push(new URL(route.request().url()).searchParams.get("after")!);
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), media_type: `image/jpeg;after=${asked.length}` } });
  });

  await review(app, "picture.docx", WORD);
  const text = app.page.getByTestId("document-text");
  const [before, after] = [text.locator(".b .picture img"), text.locator(".a .picture img")];
  await before.first().scrollIntoViewIfNeeded();
  await expect(before).toHaveAttribute("src", /^data:image\/jpeg;base64,/);
  await expect(after).toHaveAttribute("src", /after=1/);
  await app.page.getByRole("button", { name: "Закрасить", exact: true }).click();
  await expect(after).toHaveAttribute("src", /after=2/);
  expect(asked).toEqual(["placeholder", "blackout"]);
  await app.page.getByRole("button", { name: "Метки", exact: true }).click();

  // One the program cannot draw is told of.
  await expect(text.locator(".b .picture.none")).toContainText("Проверьте её в самом документе");
});

test("a QR code in a picture of a Word file is shown under it, and painted over in it", async ({ app }) => {
  const asked: string[] = [];
  await app.page.route(/\/pictures\/1\?.*after=/, async (route) => {
    asked.push(route.request().url());
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...(await response.json()), media_type: `image/jpeg;after=${asked.length}` } });
  });
  await review(app, "code.docx", CODE);
  const text = app.page.getByTestId("document-text");
  await expect(text.locator(".a .picture img")).toHaveAttribute("src", /after=1/);
  const row = text.locator("[data-block*=code]");
  await expect(row.locator(".b")).toHaveText(LINK);
  await expect(row.locator(".a")).toHaveText("█████");
  // The picture, the code, and only then the text after it.
  const tops = [text.locator(".b .picture"), row.locator(".b"), text.locator(".b", { hasText: "После картинки" })];
  const places = await Promise.all(tops.map(async (e) => (await e.boundingBox())!.y));
  expect(places).toEqual([...places].sort((x, y) => x - y));

  await app.page.getByRole("button", { name: "К экспорту" }).click();
  const output = join(OUTPUT, "code-painted.docx");
  rmSync(output, { force: true });
  await app.saveTo(output);
  await app.page.getByRole("button", { name: "Экспортировать" }).click();
  await expect(app.page.getByTestId("export-done")).toContainText("Проверка экспорта пройдена");
  await expect(app.page.getByTestId("report")).toContainText("QR-коды");
  const python = join(REPOSITORY, ".venv", "bin", "python");
  expect(execFileSync(python, ["-c", MIDDLE, output], { cwd: REPOSITORY, encoding: "utf8" }).trim()).toBe("0");
});

test("cells of a workbook look as in Excel", async ({ app }) => {
  await review(app, "look.xlsx", EXCEL);
  const cell = (words: string) => app.page.locator(".b .cell").filter({ hasText: words });
  expect(await css(cell("Сумма").locator(".bold"), "font-weight")).toBe("700");
  expect(await css(cell("1250").locator(".text"), "text-align")).toBe("right");
  expect(await css(cell("Сумма"), "background-color")).not.toBe(await css(cell("1250"), "background-color"));
});

// The picture holds a number, large enough to be read with OCR.
const WORD = `
import io, sys, docx, pymupdf
from docx.shared import Cm
from engine.parsers.ooxml.package import OoxmlPackage
d = docx.Document()
h = d.add_heading("Договор услуг", 1); h.alignment = 1
for text in ("Предмет договора", "Сроки работ"):
    d.add_paragraph(text, style="List Number")
p = d.add_paragraph("Обычный текст, ")
p.add_run("важное слово").bold = True
p.add_run(" и ещё немного.")
d.add_paragraph("первый пункт", style="List Bullet")
page = pymupdf.open().new_page(width=420, height=80)
page.insert_text((20, 45), "IIN 900101300126", fontsize=22)
d.add_picture(io.BytesIO(page.get_pixmap(dpi=200).tobytes("png")), width=Cm(12))
d.paragraphs[-1].alignment = 1
blank = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 30, 30), 0); blank.clear_with(90)
d.add_paragraph("Подпись:")
d.add_picture(io.BytesIO(blank.tobytes("png")), width=Cm(2))
b = io.BytesIO(); d.save(b)
k = OoxmlPackage.open(b.getvalue())
last = sorted(n for n in k.names if n.startswith("word/media/"))[-1]
open(sys.argv[1], "wb").write(k.rebuild(set(), replaced={last: b"\\x01\\x00\\x00\\x00 as an EMF begins"}))
`;

const LINK = "https://pay.example.kz/invoice?id=2041";
const CODE = `
import io, sys, docx
from docx.shared import Cm
from tests.documents.code_builder import code_pixels, on_sheet, png
d = docx.Document()
d.add_paragraph("Счёт на оплату")
d.add_picture(io.BytesIO(png(on_sheet(code_pixels("${LINK}"), 900, 800))), width=Cm(12))
d.add_paragraph("После картинки")
d.save(sys.argv[1])
`;

/** How light the middle of the code is in the exported file. */
const MIDDLE = `
import sys, pymupdf
from engine.parsers.ooxml.package import OoxmlPackage
k = OoxmlPackage.open(open(sys.argv[1], "rb").read())
print(pymupdf.Pixmap(k.read("word/media/image1.png")).pixel(330, 330)[0])
`;

const EXCEL = `
import sys, openpyxl
from openpyxl.styles import Font, PatternFill
w = openpyxl.Workbook(); s = w.active
s.append(["Работа", "Сумма"]); s.append(["Проверка", 1250])
for c in s[1]:
    c.font = Font(bold=True); c.fill = PatternFill("solid", fgColor="FFCCDDEE")
w.save(sys.argv[1])
`;
