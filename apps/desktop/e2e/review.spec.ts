import { execFileSync } from "node:child_process";
import { join } from "node:path";

import { DOCUMENTS, REPOSITORY } from "./environment";
import { expect, test, type App } from "./fixtures";

async function review(app: App, name = "contract.txt", kind?: "Текст") {
  const card = await app.analyzed(join(DOCUMENTS, name), name);
  await card.getByRole("button", { name: "Перейти к проверке" }).click();
  if (kind !== undefined) await app.page.getByRole("button", { name: kind, exact: true }).click();
  await expect(app.page.getByTestId("document-text")).toBeVisible();
}

const summary = (app: App) => app.page.getByTestId("review-summary");
const message = (app: App) => app.page.getByTestId("review-message");

test("the document is shown before and after, also past an emoji", async ({ app }) => {
  await review(app);
  for (const value of ["900101300123", "+7 701 000 12 34", "aigerim.test@example.kz"]) {
    await expect(app.mark(value)).toHaveAttribute("data-hidden", "true");
    await expect(app.after().filter({ hasText: value })).toHaveCount(0);
  }
  // The second name follows an emoji (two UTF-16 units, one code point).
  await expect(app.mark("Айгерим Тестова")).toHaveCount(2);
  await expect(app.after().filter({ hasText: "[PERSON_001] 😀 (каб. 12)" })).toBeVisible();
  await expect(app.page.getByText("Автоматическое обнаружение может пропустить данные")).toBeVisible();
});

test("one row for a value; its switch decides every occurrence, and can be undone", async ({ app }) => {
  await review(app);
  const row = app.value("Айгерим Тестова");
  await expect(row).toHaveCount(1);
  await expect(row).toContainText("2 места");
  await row.getByRole("switch").click();
  for (const mark of await app.mark("Айгерим Тестова").all()) {
    await expect(mark).toHaveAttribute("data-status", "rejected");
  }
  await expect(app.after().filter({ hasText: "Айгерим Тестова 😀" })).toBeVisible();
  await expect(row).toHaveAttribute("data-hidden", "none");

  await expect(message(app)).toContainText("Останется как есть: Айгерим Тестова (2 места)");
  await message(app).getByRole("button", { name: "Отменить" }).click();
  // Back to what it was: hidden, and not marked as checked by a person.
  for (const mark of await app.mark("Айгерим Тестова").all()) {
    await expect(mark).toHaveAttribute("data-status", "pending");
  }
  await expect(app.after().filter({ hasText: "Айгерим" })).toHaveCount(0);
});

test("a value is walked through, and one place of it can be left", async ({ app }) => {
  await review(app);
  await app.value("Айгерим Тестова").getByRole("button", { name: /Айгерим/ }).click();
  const places = app.page.getByTestId("occurrences");
  await expect(places).toContainText("1 из 2");
  await expect(app.mark("Айгерим Тестова").first()).toHaveClass("on");
  await places.getByRole("button", { name: "Следующее место" }).click();
  await expect(places).toContainText("2 из 2");
  await expect(app.mark("Айгерим Тестова").nth(1)).toHaveClass("on");
  await places.getByRole("button", { name: "Оставить здесь" }).click();
  await expect(app.mark("Айгерим Тестова").nth(1)).toHaveAttribute("data-hidden", "false");
  await expect(app.mark("Айгерим Тестова").first()).toHaveAttribute("data-hidden", "true");
  await expect(app.value("Айгерим Тестова")).toHaveAttribute("data-hidden", "some");
});

test("a click in the text selects the value in the list", async ({ app }) => {
  await review(app);
  await app.mark("10.20.30.40").click();
  await expect(app.value("10.20.30.40").getByTestId("value-details")).toBeVisible();
});

test("a replacement is checked, then given to every occurrence", async ({ app }) => {
  await review(app);
  await app.mark("Айгерим Тестова").first().click();
  const details = app.page.getByTestId("value-details");
  await details.getByRole("button", { name: "Изменить" }).click();
  const field = details.getByLabel("Замена");
  await field.fill("[Айгерим]");
  await expect(details).toContainText("Замена не должна содержать значение или его часть.");
  await expect(details.getByRole("button", { name: "Сохранить" })).toBeDisabled();
  await field.fill("[ИСПОЛНИТЕЛЬ]");
  await details.getByRole("button", { name: "Сохранить" }).click();
  await expect(details.getByTestId("value-replacement")).toHaveText("[ИСПОЛНИТЕЛЬ]");
  await expect(app.page.locator(".a mark", { hasText: "[ИСПОЛНИТЕЛЬ]" })).toHaveCount(2);
});

for (const [name, column] of [["before", "b"], ["after", "a"]] as const) {
  test(`what was missed is selected in the text ${name} and hidden`, async ({ app }) => {
    await review(app);
    await app.selectText("каб. 12", column);
    const picked = app.page.getByTestId("picked");
    await expect(picked.getByTestId("picked-value")).toHaveText("каб. 12");
    await picked.getByRole("button", { name: "Скрыть везде" }).click();
    await expect(message(app)).toContainText("Скрыто: каб. 12 (1 место)");
    await expect(app.mark("каб. 12")).toHaveAttribute("data-status", "approved");
    await expect(app.after().filter({ hasText: "каб. 12" })).toHaveCount(0);
  });
}

test("any text can be hidden as «Другое»: a paragraph by a triple click", async ({ app }) => {
  await review(app);
  const picked = app.page.getByTestId("picked");
  const title = "Договор оказания услуг № 7-2026";
  await app.page.locator(".b.text", { hasText: title }).click({ clickCount: 3 });
  await expect(picked.getByTestId("picked-value")).toHaveText(title);
  await expect(picked).toContainText("1 место");
  await picked.getByRole("combobox").click();
  await app.page.getByRole("option", { name: "Другое" }).click();
  await picked.getByRole("button", { name: "Скрыть везде" }).click();
  await expect(app.after().filter({ hasText: title })).toHaveCount(0);
  await expect(app.after().filter({ hasText: "[OTHER_001]" })).toHaveCount(1);
  await expect(app.page.getByTestId("values-OTHER")).toContainText("Другое");

  // A passage is offered as «Другое» at once; the values in it stay found.
  await app.mark("900101300123").click({ clickCount: 3 }); // its line
  await expect(picked.getByRole("combobox")).toHaveText("Другое");
  await picked.getByRole("button", { name: "Скрыть везде" }).click();
  await expect(app.after().filter({ hasText: "[OTHER_002]" })).toHaveCount(1);
  await expect(app.after().filter({ hasText: "[KZ_IIN_001]" })).toHaveCount(0);
  await app.page.getByTestId("values-OTHER").getByTestId("value-row").filter({ hasText: "ИИН" }).getByRole("switch").click();
  await expect(app.after().filter({ hasText: "[KZ_IIN_001]" })).toHaveCount(1);
});

test("a selection over several paragraphs is explained", async ({ app }) => {
  await review(app);
  const from = (await app.page.locator(".b.text", { hasText: "Договор оказания" }).boundingBox())!;
  const to = (await app.page.locator(".b.text", { hasText: "Сервер отчётов" }).boundingBox())!;
  await app.page.mouse.move(from.x + 40, from.y + 12);
  await app.page.mouse.down();
  await app.page.mouse.move(to.x + 90, to.y + 12, { steps: 8 });
  await app.page.mouse.up();
  await expect(app.page.getByTestId("picked")).toContainText("Выделено несколько абзацев");
  await app.page.keyboard.press("Escape");
  await expect(app.page.getByTestId("picked")).toHaveCount(0);
});

test("a missed value can be typed instead", async ({ app }) => {
  await review(app);
  const search = app.page.getByLabel("Найти или добавить");
  await search.fill("нет такого текста");
  await expect(app.page.getByText("В документе такого текста нет.")).toBeVisible();
  await search.fill("каб. 12");
  const add = app.page.getByTestId("add-value");
  await expect(add).toContainText("1 место");
  await add.getByRole("button", { name: "Скрыть везде" }).click();
  await expect(app.mark("каб. 12")).toHaveAttribute("data-status", "approved");
  await search.fill("айгерим");
  await expect(app.page.getByTestId("value-row")).toHaveCount(1);
});

test("what the model only suggests is asked about, and kept until hidden", async ({ app }) => {
  await review(app);
  const row = app.page.getByTestId("doubtful").getByTestId("value-row").filter({ hasText: "Northwind Example" });
  await expect(row).toContainText("Пока останется в документе как есть");
  await expect(app.after().filter({ hasText: "Northwind Example" })).toBeVisible();
  await row.getByRole("button", { name: "Скрыть" }).click();
  await expect(app.after().filter({ hasText: "Northwind Example" })).toHaveCount(0);
  await expect(app.page.getByTestId("doubtful").filter({ hasText: "Northwind Example" })).toHaveCount(0);
  await expect(app.value("Northwind Example")).toHaveAttribute("data-hidden", "all");
});

test("confirming marks what is hidden as checked by a person", async ({ app }) => {
  await review(app);
  await app.page.getByRole("button", { name: /^Подтвердить:/ }).click();
  await expect(app.mark("aigerim.test@example.kz")).toHaveAttribute("data-status", "approved");
  await expect(app.page.getByRole("button", { name: /^Подтвердить:/ })).toHaveCount(0);
});

test("the text after is blacked out on demand, and the export follows", async ({ app }) => {
  await review(app);
  await app.page.getByTestId("document-text").getByRole("button", { name: "Закрасить" }).click();
  await expect(app.page.locator(".a mark").first()).toHaveText("█████");
  await app.page.getByRole("button", { name: "К экспорту" }).click();
  await expect(app.page.getByRole("radio", { name: /Закрашивать/ })).toBeChecked();
});

test("a long PDF: pages, and a name broken over a line", async ({ app }) => {
  execFileSync(join(REPOSITORY, ".venv", "bin", "python"), ["-c", LONG_PDF, join(DOCUMENTS, "long.pdf")]);
  await review(app, "long.pdf", "Текст");
  const page = app.page.getByLabel("Страница", { exact: true });
  await expect(page).toHaveValue("1");
  await expect(app.page.getByTestId("pages-seen")).toHaveText("Просмотрено страниц: 1 из 12");
  await page.fill("9");
  await page.press("Enter");
  await expect(page).toHaveValue("9");
  await expect(app.page.getByTestId("pages-seen")).toHaveText("Просмотрено страниц: 2 из 12");

  // The invented name no recognizer knows stands once in a line and once over two.
  await app.page.getByLabel("Найти или добавить").fill("Жъэюъ Ыщэжъ");
  await expect(app.page.getByTestId("add-value")).toContainText("2 места");
  await app.page.getByTestId("add-value").getByRole("button", { name: "Скрыть везде" }).click();
  await expect(message(app)).toContainText("(2 места)");
  await expect(app.after().filter({ hasText: /Жъэюъ|Ыщэжъ/ })).toHaveCount(0);
  await expect(summary(app)).toContainText("Будет скрыто: ");
});

// Twelve pages; the name breaks over a line on the eleventh.
const LONG_PDF = `
import sys, pymupdf
d = pymupdf.open()
for n in range(1, 13):
    page = d.new_page()
    lines = [f"{n}. Исполнитель оказывает услуги в срок по договору", "и передаёт результат Заказчику по акту."]
    if n == 3:
        lines = ["Журнал ведёт Жъэюъ Ыщэжъ и сдаёт его в архив", "каждый месяц без напоминаний."]
    if n == 11:
        lines = ["За сохранность журнала в архиве отвечает Жъэюъ", "Ыщэжъ до конца года."]
    rest = "<p>Стороны исполняют обязательства надлежащим образом и в срок.</p>" * 24
    page.insert_htmlbox((60, 40, 540, 800), "<p>" + "<br>".join(lines) + "</p>" + rest)
d.save(sys.argv[1])
`;
