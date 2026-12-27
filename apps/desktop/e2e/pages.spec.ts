import { execFileSync } from "node:child_process";
import { rmSync } from "node:fs";
import { join } from "node:path";

import type { Locator } from "@playwright/test";

import { DOCUMENTS, OUTPUT, REPOSITORY } from "./environment";
import { expect, test, type App } from "./fixtures";

const python = (code: string, ...args: string[]) =>
  execFileSync(join(REPOSITORY, ".venv", "bin", "python"), ["-c", code, ...args], { encoding: "utf-8" });

async function pages(app: App, name: string) {
  python(SIGNED_PDF, join(DOCUMENTS, name));
  const card = await app.analyzed(join(DOCUMENTS, name), name);
  await card.getByRole("button", { name: "Перейти к проверке" }).click();
  await expect(app.page.getByTestId("page-1").locator("img")).toBeVisible();
}

const message = (app: App) => app.page.getByTestId("review-message");
const summary = (app: App) => app.page.getByTestId("review-summary");

/** Drag over a page, from one place to another (shares of the page). */
async function drag(app: App, sheet: Locator, from: [number, number], to: [number, number]) {
  // The middle of the gesture to the middle of the view.
  await sheet.evaluate((page, y) => {
    const view = page.closest("[data-testid=document-pages]")!;
    const [a, b] = [page.getBoundingClientRect(), view.getBoundingClientRect()];
    view.scrollTop += a.top + y * a.height - (b.top + b.height / 2);
  }, (from[1] + to[1]) / 2);
  const box = (await sheet.boundingBox())!;
  const at = ([x, y]: [number, number]) => [box.x + x * box.width, box.y + y * box.height] as const;
  await app.page.mouse.move(...at(from));
  await app.page.mouse.down();
  await app.page.mouse.move(...at(to), { steps: 6 });
  await app.page.mouse.up();
}

test("the real page: what was found is highlighted and chosen by a click", async ({ app }) => {
  await pages(app, "pages.pdf");
  const mark = app.page.getByTestId("page-1").locator(".mark").first();
  await expect(mark).toHaveAttribute("data-hidden", "true");
  await mark.click();
  const row = app.value("900101300126");
  await expect(row.getByTestId("value-details")).toBeVisible();
  await row.getByRole("switch").click();
  await expect(mark).toHaveAttribute("data-hidden", "false");
  // The other places of the value are on the next pages.
  await app.page.getByRole("button", { name: "Следующее место" }).click();
  await expect(app.page.getByTestId("page-2").locator(".mark.on")).toBeInViewport();
  await expect(app.page.getByLabel("Страница", { exact: true })).toHaveValue("2");
  // The text is one click away.
  await app.page.getByRole("button", { name: "Текст", exact: true }).click();
  await expect(app.mark("900101300126").first()).toBeVisible();
  await app.page.getByRole("button", { name: "Страница", exact: true }).click();
  await expect(app.page.getByTestId("page-1").locator("img")).toBeVisible();
});

test("a signature is painted over, on one page or on all, and is gone from the file", async ({ app }) => {
  await pages(app, "signed.pdf");
  const first = app.page.getByTestId("page-1");
  await drag(app, first, [0.1, 0.44], [0.42, 0.58]);
  const area = first.locator("[data-area]");
  await expect(area).toHaveCount(1);
  await expect(message(app)).toContainText("Закрашено на стр. 1");
  await expect(summary(app)).toContainText("и 1 область");
  await expect(app.page.getByTestId("area-row")).toContainText("стр. 1");

  await app.page.getByTestId("area-menu").getByRole("button", { name: "На всех страницах" }).click();
  await expect(app.page.getByTestId("area-row")).toContainText("на всех страницах (3)");
  await expect(app.page.getByTestId("page-3").locator("[data-area]")).toHaveCount(1);
  await message(app).getByRole("button", { name: "Отменить" }).click();
  await expect(app.page.getByTestId("area-row")).toContainText("стр. 1");
  await expect(app.page.getByTestId("page-3").locator("[data-area]")).toHaveCount(0);

  await app.page.getByRole("button", { name: "К экспорту" }).click();
  const output = join(OUTPUT, "signed-painted.pdf");
  rmSync(output, { force: true });
  await app.saveTo(output);
  await app.page.getByRole("button", { name: "Экспортировать" }).click();
  await expect(app.page.getByTestId("export-done")).toContainText("Проверка экспорта пройдена");
  await expect(app.page.getByTestId("report")).toContainText("областей закрашено: 1");
  // Per page: curves left in the file, and whether the place is black.
  expect(JSON.parse(python(CURVES, output))).toEqual([[0, true], [1, false], [1, false]]);
});

test("an area is moved, resized, moved by keys and removed", async ({ app }) => {
  await pages(app, "moved.pdf");
  const first = app.page.getByTestId("page-1");
  await drag(app, first, [0.1, 0.44], [0.3, 0.54]);
  const area = first.locator("[data-area]");
  const share = async () => {
    const [a, page] = [(await area.boundingBox())!, (await first.boundingBox())!];
    return [a.x - page.x, a.y - page.y, a.width, a.height].map((v, i) =>
      Number((v / (i % 2 === 0 ? page.width : page.height)).toFixed(2)),
    );
  };
  expect(await share()).toEqual([0.1, 0.44, 0.2, 0.1]);
  await drag(app, first, [0.2, 0.49], [0.4, 0.39]);
  expect(await share()).toEqual([0.3, 0.34, 0.2, 0.1]);
  await expect(message(app)).toContainText("Область передвинута");
  await drag(app, first, [0.5, 0.44], [0.6, 0.54]); // its lower right corner
  expect(await share()).toEqual([0.3, 0.34, 0.3, 0.2]);
  await expect(message(app)).toContainText("Размер области изменён");
  await app.page.keyboard.press("Shift+ArrowDown");
  await expect.poll(share).toEqual([0.3, 0.36, 0.3, 0.2]);
  await app.page.keyboard.press("Delete");
  await expect(area).toHaveCount(0);
  await expect(app.page.getByTestId("areas")).toHaveCount(0);
  await message(app).getByRole("button", { name: "Отменить" }).click();
  await expect(area).toHaveCount(1);

  // With the tool off a drag paints nothing.
  await app.page.getByRole("button", { name: "Закрасить область" }).click();
  await drag(app, first, [0.6, 0.7], [0.8, 0.8]);
  await expect(area).toHaveCount(1);
});

test("a document without pages has only its text", async ({ app }) => {
  const card = await app.analyzed(join(DOCUMENTS, "contract.txt"), "contract.txt");
  await card.getByRole("button", { name: "Перейти к проверке" }).click();
  await expect(app.page.getByTestId("document-text")).toBeVisible();
  await expect(app.page.getByRole("button", { name: "Страница", exact: true })).toHaveCount(0);
});

// Three pages with a value and a signature drawn as a curve.
const SIGNED_PDF = `
import sys, pymupdf
d = pymupdf.open()
for n in range(1, 4):
    page = d.new_page()
    rest = "<p>Стороны исполняют обязательства надлежащим образом и в срок.</p>" * 5
    page.insert_htmlbox((60, 40, 540, 360), f"<h3>Приложение {n}</h3><p>Исполнитель, ИИН 900101300126, оказывает услуги.</p>" + rest)
    page.insert_htmlbox((60, 480, 400, 520), "<p>Исполнитель ____________________</p>")
    page.draw_bezier((90, 430), (130, 370), (170, 490), (230, 425), color=(0.1, 0.2, 0.7), width=2.5)
d.save(sys.argv[1])
`;

const CURVES = `
import json, sys, pymupdf
result = []
for page in pymupdf.open(sys.argv[1]):
    curves = sum(any(i[0] == "c" for i in d["items"]) for d in page.get_drawings())
    pixel = page.get_pixmap().pixel(160, 430)
    result.append([curves, pixel == (0, 0, 0)])
print(json.dumps(result))
`;
