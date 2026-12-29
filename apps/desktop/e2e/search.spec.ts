// The search in the review: the key, the walk through the places, where they are shown,
// and hiding what was found.
import { execFileSync } from "node:child_process";
import { writeFileSync } from "node:fs";
import { join } from "node:path";

import { DOCUMENTS, REPOSITORY } from "./environment";
import { expect, test, type App } from "./fixtures";

async function review(app: App, name = "contract.txt") {
  const card = await app.analyzed(join(DOCUMENTS, name), name);
  await card.getByRole("button", { name: "Перейти к проверке" }).click();
}

const field = (app: App) => app.page.getByLabel("Найти в документе");
const walk = (app: App) => app.page.getByTestId("search-walk");
const hits = (app: App) => app.page.getByTestId("hit");
/** The place being looked at, in the text before. */
const now = (app: App) => app.page.locator(".b .hit.now");

test("Cmd+F or Ctrl+F leads to the search, and Enter from place to place", async ({ app }) => {
  await review(app);
  await expect(app.mark("Айгерим Тестова").first()).toBeVisible();
  await expect(walk(app)).toHaveCount(0);
  await app.page.keyboard.press("ControlOrMeta+f");
  await expect(field(app)).toBeFocused();
  await app.page.keyboard.type("заказчик");
  await expect(walk(app)).toContainText("1 из 2");
  await expect(hits(app)).toHaveCount(2);
  await expect(hits(app).first()).toContainText("Заказчик: ТОО");
  await expect(hits(app).first()).toHaveAttribute("aria-current", "true");
  await expect(now(app)).toHaveText("Заказчик");
  // Both columns say where it is.
  await expect(app.page.locator(".hit")).toHaveCount(4);
  await app.page.keyboard.press("Enter");
  await expect(walk(app)).toContainText("2 из 2");
  await expect(now(app)).toHaveText("заказчик");
  await app.page.keyboard.press("Enter");
  await expect(walk(app)).toContainText("1 из 2"); // round again
  await app.page.keyboard.press("Shift+Enter");
  await expect(walk(app)).toContainText("2 из 2");
  await app.page.getByRole("button", { name: "Предыдущее совпадение" }).click();
  await expect(walk(app)).toContainText("1 из 2");
  await hits(app).nth(1).click();
  await expect(now(app)).toHaveText("заказчик");

  // The key again takes the whole field, so that another text can be typed at once.
  await app.page.keyboard.press("ControlOrMeta+f");
  await app.page.keyboard.type("нет такого текста");
  await expect(field(app)).toHaveValue("нет такого текста");
  await expect(walk(app)).toHaveText(/В документе такого текста нет\./);
  await expect(app.page.locator(".hit")).toHaveCount(0);
  await app.page.keyboard.press("Escape");
  await expect(field(app)).toHaveValue("");
  await expect(walk(app)).toHaveCount(0);
  await expect(app.value("Айгерим Тестова")).toBeVisible();
  await field(app).fill("заказчик");
  await app.page.getByRole("button", { name: "Очистить поиск" }).click();
  await expect(field(app)).toHaveValue("");
  await expect(field(app)).toBeFocused();
});

test("the search says what becomes of each place, and hides what the list has not", async ({ app }) => {
  await review(app);
  await field(app).fill("айгерим");
  await expect(app.page.getByTestId("value-row")).toHaveCount(1);
  await expect(hits(app)).toHaveCount(2); // the address of the mail is written "aigerim"
  await expect(hits(app).first()).toHaveAttribute("data-state", "hidden");
  await expect(hits(app).first()).toContainText("будет скрыто");
  // It is still said to be hidden in the text before, and is not in the text after.
  await expect(app.mark("Айгерим Тестова").first()).toHaveAttribute("data-hidden", "true");
  await expect(app.page.locator(".a .hit")).toHaveCount(0);
  await app.value("Айгерим Тестова").getByRole("switch").click();
  await expect(hits(app).first()).toContainText("останется в файле");
  await expect(app.page.locator(".a .hit")).toHaveCount(2);

  // The offer to hide it comes only when something of it would stay.
  const add = app.page.getByTestId("add-value");
  await expect(add).toContainText("«айгерим» целым словом: 2 места");
  await app.value("Айгерим Тестова").getByRole("switch").click();
  await expect(add).toHaveCount(0);

  // A part of a word is found, but only whole words are hidden.
  await field(app).fill("отчёт");
  await expect(hits(app)).toHaveCount(1);
  await expect(add).toHaveCount(0);
  await field(app).fill("сервер ОТЧЕТОВ"); // ё or е, any case
  await expect(hits(app)).toHaveCount(1);
  await field(app).fill("сервер отчётов");
  await expect(add).toContainText("«сервер отчётов» целым словом: 1 место. В списке его нет.");
  await expect(add.getByRole("combobox")).toHaveText("Другое");
  await add.getByRole("button", { name: "Скрыть везде" }).click();
  await expect(add).toHaveCount(0);
  await expect(field(app)).toHaveValue("сервер отчётов");
  await expect(hits(app)).toContainText("будет скрыто");
  await expect(app.after().filter({ hasText: "Сервер" })).toHaveCount(0);
});

test("on a page the places are shown where they are", async ({ app }) => {
  const at = JSON.parse(python(PAGES, "search.pdf")) as number[];
  await review(app, "search.pdf");
  await expect(app.page.getByTestId("page-1").locator("img")).toBeVisible();
  await field(app).fill("береке-авто");
  await expect(walk(app)).toContainText("1 из 3, стр. 1");
  const found = (page: number) => app.page.getByTestId(`page-${page}`).locator(".found");
  await expect(found(1)).toHaveCount(1);
  await expect(app.page.getByTestId("page-1").locator(".found.now")).toBeInViewport();
  // On the words themselves.
  const [sheet, word] = [(await app.page.getByTestId("page-1").boundingBox())!, (await found(1).boundingBox())!];
  const shown = [
    (word.x - sheet.x) / sheet.width,
    (word.y - sheet.y) / sheet.height,
    word.width / sheet.width,
    word.height / sheet.height,
  ];
  shown.forEach((share, i) => expect(Math.abs(share - at[i])).toBeLessThan(0.01));

  await field(app).press("Enter");
  await expect(walk(app)).toContainText("2 из 3, стр. 3");
  await expect(app.page.getByTestId("page-3").locator(".found.now")).toBeInViewport();
  await expect(app.page.getByLabel("Страница", { exact: true })).toHaveValue("3");
  await field(app).press("Enter");
  // One that goes on in the next line has two boxes and is one place.
  await expect(walk(app)).toContainText("3 из 3, стр. 4");
  await expect(app.page.getByTestId("page-4").locator(".found.now")).toHaveCount(2);

  // Hidden, it is gone from the page after.
  await app.page.getByRole("button", { name: "Рядом" }).click();
  await expect(app.page.getByTestId("page-after-4").locator(".found")).toHaveCount(2);
  await app.value("Береке-Авто").getByRole("button", { name: "Скрыть" }).click(); // only suggested so far
  await expect(app.page.getByTestId("page-after-4").locator(".found[data-state=hidden]")).toHaveCount(2);
  await expect(app.page.getByTestId("page-4").locator(".mark[data-hidden=true]")).toHaveCount(2);

  // The text shows the same place.
  await app.page.getByRole("button", { name: "Текст", exact: true }).click();
  await expect(now(app)).toBeInViewport();
  await expect(walk(app)).toContainText("3 из 3");
});

test("one thing is looked at at a time: a place of the search, or a value", async ({ app }) => {
  await review(app);
  await field(app).fill("исполнитель");
  await expect(now(app)).toHaveCount(1);
  await app.mark("10.20.30.40").click();
  await expect(app.value("10.20.30.40").getByTestId("value-details")).toBeVisible(); // though not searched for
  await expect(now(app)).toHaveCount(0);
  await expect(app.page.locator(".b .hit")).toHaveCount(1);
  await field(app).press("Enter");
  await expect(now(app)).toHaveCount(1);
  await expect(app.page.getByTestId("value-details")).toHaveCount(0);
});

test("a long text: the place far below is shown, and a flood of places is no trouble", async ({ app }) => {
  const lines = Array.from({ length: 2100 }, () => "Работы ведутся в срок.");
  lines[2050] = "Журнал сдаёт мастер из мастерской «Жасмин-Сервис» на въезде.";
  writeFileSync(join(DOCUMENTS, "long-search.txt"), lines.join("\n\n"));
  await review(app, "long-search.txt");
  await field(app).fill("жасмин");
  await expect(walk(app)).toContainText("1 из 1");
  await expect(now(app)).toBeInViewport();
  await field(app).fill("работы");
  await expect(walk(app)).toContainText("1 из 2000+");
  await expect(now(app)).toBeInViewport();
  await expect(hits(app)).toHaveCount(50);
  await app.page.getByRole("button", { name: "Показать ещё (1950)" }).click();
  await expect(hits(app)).toHaveCount(100);
  await field(app).press("Shift+Enter"); // the last of them
  await expect(walk(app)).toContainText("2000 из 2000+");
  await expect(now(app)).toBeInViewport();
  await expect(app.page.getByText("Показаны первые 2000 мест. Уточните запрос.")).toBeVisible();
  await field(app).fill("работы ведутся ".repeat(330));
  await expect(walk(app)).toContainText("В документе такого текста нет.");
});

function python(program: string, name: string): string {
  const arguments_ = ["-c", program, join(DOCUMENTS, name)];
  return execFileSync(join(REPOSITORY, ".venv", "bin", "python"), arguments_, { encoding: "utf-8" });
}

// Four pages; the invented name stands on the first, the third, and over two lines on the
// fourth. Prints where it is on the first, in shares of the page.
const PAGES = `
import json, sys, pymupdf
d = pymupdf.open()
for text in (
    "Сервис «Береке-Авто» принял работы.",
    "Стороны претензий не имеют.",
    "Осмотр проводил мастер из «Береке-Авто».",
    "Ключи и запасное колесо хранятся в сервисе «Береке-<br>Авто» до конца недели.",
):
    page = d.new_page()
    page.insert_htmlbox((60, 200, 540, 300), f"<p>{text}</p>")
[found] = d[0].search_for("Береке-Авто")
print(json.dumps([found.x0 / 595, found.y0 / 842, found.width / 595, found.height / 842]))
d.save(sys.argv[1])
`;
