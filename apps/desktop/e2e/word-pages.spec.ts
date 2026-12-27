import { execFileSync } from "node:child_process";
import { join } from "node:path";

import { DOCUMENTS, REPOSITORY } from "./environment";
import { expect, test, type App } from "./fixtures";

async function review(app: App, name: string, code: string) {
  const path = join(DOCUMENTS, name);
  execFileSync(join(REPOSITORY, ".venv", "bin", "python"), ["-c", code, path]);
  const card = await app.analyzed(path, name);
  await card.getByRole("button", { name: "Перейти к проверке" }).click();
  await expect(app.page.getByTestId("document-text")).toBeVisible();
}

test("a Word file is turned page by page, about where Word broke it", async ({ app }) => {
  await review(app, "pages.docx", MARKED);
  const { page } = app;
  const text = page.getByTestId("document-text");
  const number = page.getByRole("textbox", { name: "Страница" });
  const title = (n: number) => text.locator(".b.note", { hasText: `стр. ${n}, примерно` });

  await expect(page.getByText("из 30", { exact: true })).toBeVisible();
  await expect(page.getByText("≈ стр.")).toBeVisible();
  await page.getByRole("button", { name: /^Следующая страница/ }).click();
  await expect(title(2)).toBeInViewport();
  await page.keyboard.press("ArrowRight");
  await expect(number).toHaveValue("3");
  // The table goes on over a page: its rows are where they were.
  await expect(text.locator('section[data-page="3"] .b .cell')).toHaveText(["Строка 3", "Строка 4"]);

  await number.fill("30");
  await number.press("Enter");
  await expect(title(30)).toBeInViewport();
  await expect(number).toHaveValue("30");
});

test("a Word file's pages, small: where something was found, and the way there", async ({ app }) => {
  await review(app, "small.docx", MARKED);
  const { page } = app;
  const small = page.getByTestId("thumbnails");
  await expect(small.getByRole("button")).toHaveCount(30);
  const far = small.getByRole("button", { name: /^Страница 20,/ });
  await expect(far).toHaveAccessibleName(/ещё не просмотрена, скрыто мест: 1/);
  await far.click();
  await expect(page.getByTestId("document-text").locator(".b mark", { hasText: "+7 701 123 45 67" })).toBeInViewport();
  await expect(far).toHaveAttribute("aria-current", "page");
  // Right under the headings, whatever was drawn around it on the way.
  const top = (await page.getByTestId("document-text").boundingBox())!.y;
  await expect
    .poll(async () => Math.round((await page.locator('section[data-page="20"]').boundingBox())!.y - top))
    .toBeLessThanOrEqual(52);
  await expect(far).toHaveAccessibleName(/, просмотрена/);
  // What will be hidden is drawn; kept after all, it is not.
  await expect(far.locator("path").last()).toHaveAttribute("d", /^M/);
  await app.value("+7 701 123 45 67").getByRole("switch").click();
  await expect(far.locator("path").last()).toHaveAttribute("d", "");

  await page.getByRole("button", { name: "Миниатюры" }).click();
  await expect(small).toHaveCount(0);
  await page.getByRole("button", { name: "Миниатюры" }).click();
});

test("a Word file that does not say where its pages are has none", async ({ app }) => {
  await review(app, "unmarked.docx", MARKED.replaceAll("lastRenderedPageBreak", "noBreakHyphen"));
  await expect(app.page.getByText("Пункт 1.").first()).toBeVisible();
  await expect(app.page.getByText("примерно")).toHaveCount(0);
  await expect(app.page.getByTestId("thumbnails")).toHaveCount(0);
});

// 30 pages, marked as Word marks them; a table over the edge of pages 2 and 3.
const MARKED = `
import sys, docx
from docx.oxml import OxmlElement
d = docx.Document()
def write(paragraph, text, new=False):
    run = paragraph.add_run()
    if new:
        run._r.append(OxmlElement("w:lastRenderedPageBreak"))
    run.add_text(text)
for n in range(1, 31):
    if n != 3:
        write(d.add_paragraph(), f"Пункт {n}. Общие условия работы.", n > 1)
    if n == 20:
        write(d.add_paragraph(), "Телефон: +7 701 123 45 67")
    if n == 2:
        t = d.add_table(4, 1)
        for i in range(4):
            write(t.cell(i, 0).paragraphs[0], f"Строка {i + 1}", i == 2)
    for i in range(3 + n % 6 * 2):
        write(d.add_paragraph(), "Стороны выполняют работы в срок и сообщают о задержках. " * (1 + i % 4))
d.save(sys.argv[1])
`;
