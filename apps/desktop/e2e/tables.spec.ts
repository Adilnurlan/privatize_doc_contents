import { execFileSync } from "node:child_process";
import { join } from "node:path";

import type { Locator } from "@playwright/test";

import { DOCUMENTS, REPOSITORY } from "./environment";
import { expect, test, type App } from "./fixtures";

async function review(app: App, name: string, code: string) {
  const path = join(DOCUMENTS, name);
  execFileSync(join(REPOSITORY, ".venv", "bin", "python"), ["-c", code, path]);
  const card = await app.analyzed(path, name);
  await card.getByRole("button", { name: "Перейти к проверке" }).click();
  await expect(app.page.getByTestId("table").first()).toBeVisible();
}

const box = async (element: Locator) => (await element.boundingBox())!;
const cell = (app: App, side: "a" | "b", text: string) =>
  app.page.locator(`.${side} .cell`).filter({ hasText: text });

test("a table of a Word file stands as a table, before and after", async ({ app }) => {
  await review(app, "table.docx", DOCX);
  const [name, phone] = [await box(cell(app, "b", "Иванов Иван")), await box(cell(app, "b", "+7 701 123 45 67"))];
  expect(phone.y).toBeCloseTo(name.y, 0);
  expect(phone.x).toBeCloseTo(name.x + name.width, 0);
  // The same row after, level with it.
  const replaced = await box(cell(app, "a", "[PHONE_NUMBER_001]"));
  expect(replaced.y).toBeCloseTo(name.y, 0);
  expect(replaced.x).toBeGreaterThan(phone.x);
  // Merged cells: one over all three columns, one over two rows.
  const [title, term] = [await box(cell(app, "b", "Ответственные лица")), await box(cell(app, "b", "до июля"))];
  expect(title.width).toBeGreaterThan(name.width + phone.width);
  const [first, second] = [await box(cell(app, "b", "Проверка")), await box(cell(app, "b", "Заключение"))];
  expect(term.y).toBeCloseTo(first.y, 0);
  expect(term.y + term.height).toBeCloseTo(second.y + second.height, 0);

  // Values are chosen, and missed text is hidden, in cells as elsewhere.
  await cell(app, "b", "+7 701 123 45 67").locator("mark").click();
  await expect(app.value("+7 701 123 45 67").getByTestId("value-details")).toBeVisible();
  await app.selectText("Секретный отдел", "b");
  await app.page.getByTestId("picked").getByRole("button", { name: "Скрыть везде" }).click();
  await expect(cell(app, "a", "Секретный отдел")).toHaveCount(0);
});

test("a large workbook: sheets, sticky headings, only what is near is drawn", async ({ app }) => {
  await review(app, "large.xlsx", XLSX);
  const text = app.page.getByTestId("document-text");
  await expect(text.getByText("Скрытый лист").first()).toBeAttached();
  // 4200 cells on each side; everything is in the document, a part of it on the page.
  expect(await text.locator(".b .cell").count()).toBeLessThan(1500);

  // A value far down: it is drawn, scrolled to, and the headings are still there.
  await app.value("last@example.kz").getByRole("button").first().click();
  const last = cell(app, "b", "last@example.kz");
  await expect(last.locator("mark.on")).toBeInViewport();
  const heading = cell(app, "b", "Почта");
  await expect(heading).toBeInViewport();
  await expect(text.locator(".b .ruler", { hasText: /^590$/ })).toBeInViewport();

  // Both sides of a wide table scroll sideways together, with their headings.
  const at = async () => [(await box(heading)).x - (await box(last)).x, (await box(cell(app, "a", "Почта"))).x];
  const [apart, before] = await at();
  expect(apart).toBeCloseTo(0, 0);
  const row = text.locator(".b.cells").filter({ has: app.page.locator("mark.on") });
  await row.evaluate((element) => (element.scrollLeft += 120));
  await expect.poll(async () => Math.round((await at())[1] - before)).not.toBe(0);
  expect((await at())[0]).toBeCloseTo(0, 0);

  // Only the rows with something found, under the headings.
  await app.page.getByRole("checkbox", { name: "Только фрагменты с находками" }).check();
  await expect(text.locator(".b .ruler.number").first()).toHaveText("1");
  await expect(cell(app, "b", "Без данных")).toHaveCount(2);
  await expect(text.locator(".b .cell mark")).toHaveCount(2);
});

test("what is on screen stays in place while the text above it is drawn", async ({ app }) => {
  await review(app, "jump.xlsx", XLSX);
  const text = app.page.getByTestId("document-text");
  await text.evaluate((view) => (view.scrollTop = view.scrollHeight / 2));
  await app.page.waitForTimeout(300);
  // Up by small steps, over rows whose height was only guessed.
  for (let i = 0; i < 12; i++) {
    const moved = await text.evaluate(async (view) => {
      const top = view.getBoundingClientRect().top;
      const row = [...view.querySelectorAll(".b .ruler.number")].find((e) => e.getBoundingClientRect().top > top + 200)!;
      const before = row.getBoundingClientRect().top;
      view.scrollTop -= 150;
      await new Promise((resolve) => setTimeout(resolve, 80));
      return row.isConnected ? row.getBoundingClientRect().top - before : 150;
    });
    expect(Math.abs(moved - 150)).toBeLessThanOrEqual(2);
  }
});

test("a CSV file is a table with its rows and columns", async ({ app }) => {
  await review(app, "people.csv", CSV);
  await expect(app.page.locator(".b .ruler", { hasText: /^C$/ })).toBeVisible();
  await expect(cell(app, "a", "[PERSON_001]").first()).toBeVisible();
});

const DOCX = `
import sys, docx
d = docx.Document()
d.add_paragraph("Приложение к договору.")
rows = [("Ответственные лица", "", ""), ("Имя", "Телефон", "Отдел"),
        ("Иванов Иван Иванович", "+7 701 123 45 67", "Секретный отдел"),
        ("Проверка", "до июля", "450 000"), ("Заключение", "", "600 000")]
t = d.add_table(len(rows), 3)
for r, row in enumerate(rows):
    for c, x in enumerate(row):
        t.cell(r, c).text = x
t.cell(0, 0).merge(t.cell(0, 2))
t.cell(3, 1).merge(t.cell(4, 1))
d.save(sys.argv[1])
`;

// Rows of different heights; two values found, one of them far down.
const XLSX = `
import sys, openpyxl
w = openpyxl.Workbook()
s = w.active
s.title = "Список"
s.append(["Номер", "Описание", "Почта", "Отдел", "Город", "Этаж", "Примечание"])
for i in range(2, 601):
    mail = {5: "first@example.kz", 590: "last@example.kz"}.get(i, "нет")
    s.append([i, "Без данных " * (1 + i % 7 * 4), mail, "Отдел проверки", "Алматы", i % 9, "Комната для встреч и переговоров"])
h = w.create_sheet("Запас")
h.sheet_state = "hidden"
h["A1"] = "Пусто"
w.save(sys.argv[1])
`;

const CSV = `
import sys
open(sys.argv[1], "w", encoding="utf-8").write("ФИО,Город,Телефон\\n" + "Иванов Иван Иванович,Алматы,+7 701 123 45 67\\n" * 3)
`;
