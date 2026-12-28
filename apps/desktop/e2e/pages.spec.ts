import { execFileSync } from "node:child_process";
import { rmSync } from "node:fs";
import { join } from "node:path";

import type { Locator } from "@playwright/test";

import { DOCUMENTS, OUTPUT, REPOSITORY } from "./environment";
import { expect, test, type App } from "./fixtures";

const python = (code: string, ...args: string[]) =>
  execFileSync(join(REPOSITORY, ".venv", "bin", "python"), ["-c", code, ...args], { encoding: "utf-8" });

async function pages(app: App, name: string, program = SIGNED_PDF) {
  python(program, join(DOCUMENTS, name));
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
    // As a person scrolls: after a change of view the window holds its place for a moment,
    // and lets go of it at the wheel (settle.ts).
    view.dispatchEvent(new WheelEvent("wheel"));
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

test("a QR code is a value of its own, painted over in the file", async ({ app }) => {
  await pages(app, "codes.pdf", CODES_PDF);
  const [read, unread] = [app.value("https://pay.example.kz/invoice?id=2041"), app.value("QR 1")];
  await expect(read).toHaveAttribute("data-hidden", "all");
  await expect(unread).toContainText("Похоже на QR-код, но прочитать его не удалось");
  await expect(app.page.getByTestId("page-1").locator(".mark")).toHaveCount(2);
  await read.getByRole("button", { name: "https://pay" }).click();
  await expect(app.page.getByTestId("page-1").locator(".mark.on")).toBeInViewport();
  await expect(read.getByTestId("value-details")).toContainText("закрашивается целиком");
  await expect(read.getByRole("button", { name: "Изменить" })).toHaveCount(0);

  // In the text it is what it says before, and a black place after.
  await app.page.getByRole("button", { name: "Текст", exact: true }).click();
  const row = app.page.locator("[data-block*=code]").filter({ hasText: "https://pay" });
  await expect(row.locator(".b")).toHaveText("https://pay.example.kz/invoice?id=2041");
  await expect(row.locator(".a")).toHaveText("█████");
  await app.page.getByRole("button", { name: "Страница", exact: true }).click();

  await unread.getByRole("button", { name: "Оставить" }).click();
  await app.page.getByRole("button", { name: "К экспорту" }).click();
  const output = join(OUTPUT, "codes-painted.pdf");
  rmSync(output, { force: true });
  await app.saveTo(output);
  await app.page.getByRole("button", { name: "Экспортировать" }).click();
  await expect(app.page.getByTestId("export-done")).toContainText("Проверка экспорта пройдена");
  await expect(app.page.getByTestId("report")).toContainText("QR-коды");
  // The middle of the first code is black, that of the second is as it was: white.
  expect(JSON.parse(python(MIDDLES, output))).toEqual([[0, 0, 0], [255, 255, 255]]);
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

test("pages are turned by buttons and by the arrow keys", async ({ app }) => {
  // A tall window: the last page cannot reach its top.
  await app.page.setViewportSize({ width: 1200, height: 1100 });
  await pages(app, "turned.pdf");
  const number = app.page.getByLabel("Страница", { exact: true });
  const next = app.page.getByRole("button", { name: "Следующая страница" });
  const previous = app.page.getByRole("button", { name: "Предыдущая страница" });
  await expect(previous).toBeDisabled();
  await next.click();
  await next.click(); // at once: it does not wait for the scroll
  await expect(number).toHaveValue("3");
  await expect(next).toBeDisabled();
  await expect(app.page.getByTestId("page-3")).toBeInViewport();
  await app.page.waitForTimeout(400); // the look at the page after a scroll
  await expect(number).toHaveValue("3");
  await app.page.keyboard.press("ArrowLeft");
  await expect(number).toHaveValue("2");
  await previous.click();
  await expect(number).toHaveValue("1");

  // Typing and a chosen area keep the arrows for themselves.
  await number.focus();
  await app.page.keyboard.press("ArrowRight");
  await expect(number).toHaveValue("1");
  const first = app.page.getByTestId("page-1");
  await drag(app, first, [0.1, 0.44], [0.3, 0.54]);
  await expect(message(app)).toContainText("Закрашено на стр. 1");
  await app.page.keyboard.press("ArrowRight");
  await expect(message(app)).toContainText("Область передвинута");
  await expect(number).toHaveValue("1");
  await app.page.keyboard.press("Escape");
  await app.page.keyboard.press("ArrowRight");
  await expect(number).toHaveValue("2");
  await app.page.keyboard.press("ArrowLeft");
  await expect(number).toHaveValue("1");

  // The text has the same.
  await app.page.getByRole("button", { name: "Текст", exact: true }).click();
  await expect(number).toHaveValue("1");
  await next.click();
  await expect(number).toHaveValue("2");
  await app.page.keyboard.press("ArrowRight");
  await expect(number).toHaveValue("3");
});

test("small pages show what was found, painted and seen, and lead to any page", async ({ app }) => {
  python(MANY_PAGES, join(DOCUMENTS, "many.pdf"));
  const card = await app.analyzed(join(DOCUMENTS, "many.pdf"), "many.pdf");
  await card.getByRole("button", { name: "Перейти к проверке" }).click();
  const small = (n: number) => app.page.getByTestId(`thumbnail-${n}`);
  await expect(small(1).locator("img")).toBeVisible();
  await expect(small(1)).toHaveAttribute("aria-current", "page");
  await expect(small(1)).toHaveAttribute("data-seen", "true");
  await expect(small(1).locator(".found")).toHaveCount(1);
  await expect(small(2).locator(".found")).toHaveCount(0);
  // Only those on screen, or almost, are drawn.
  await expect(small(30).locator("img")).toHaveCount(0);

  await small(30).click();
  await expect(app.page.getByLabel("Страница", { exact: true })).toHaveValue("30");
  await expect(app.page.getByTestId("page-30")).toBeInViewport();
  await expect(small(30)).toHaveAttribute("aria-current", "page");
  await expect(small(30)).toHaveAttribute("data-seen", "true");
  await expect(small(20)).toHaveAttribute("data-seen", "false");
  await expect(small(30).locator("img")).toBeVisible();

  // The list follows the pages.
  await app.page.keyboard.press("ArrowLeft");
  await expect(small(29)).toHaveAttribute("aria-current", "page");
  await app.page.getByLabel("Страница", { exact: true }).fill("3");
  await app.page.keyboard.press("Enter");
  await expect(small(3)).toBeInViewport();

  // A value that stays is not marked, an area painted over is.
  await app.value("900101300126").getByRole("switch").click();
  await expect(small(1).locator(".found")).toHaveCount(0);
  await drag(app, app.page.getByTestId("page-3"), [0.1, 0.3], [0.4, 0.45]);
  await expect(small(3).locator(".painted")).toHaveCount(1);
  await expect(small(4).locator(".painted")).toHaveCount(0);

  await app.page.getByRole("button", { name: "Миниатюры" }).click();
  await expect(app.page.getByTestId("thumbnails")).toHaveCount(0);
  await app.page.getByRole("button", { name: "Миниатюры" }).click();
  await expect(small(3)).toBeInViewport();
});

test("the page after is what the export writes, and follows the review", async ({ app }) => {
  await app.page.setViewportSize({ width: 1600, height: 900 });
  await pages(app, "after.pdf");
  // A wide window shows both.
  const before = app.page.getByTestId("page-1");
  const after = app.page.getByTestId("page-after-1");
  await expect(after).toHaveAttribute("data-fresh", "true");
  const value = async () => {
    const box = (await after.locator(".mark").first().getAttribute("style"))!;
    return [...box.matchAll(/([\d.]+)%/g)].map((m) => Number(m[1]) / 100);
  };
  const [left, top, width, height] = await value();
  const inValue: [number, number] = [left! + width! / 2, top! + height! / 2];
  await app.page.getByRole("button", { name: "Закрасить", exact: true }).click();
  await expect.poll(() => darkness(after, inValue)).toBe(1);
  expect(await darkness(before, inValue)).toBeLessThan(0.7);

  // The value is left as it is: its place is not black any more.
  await after.locator(".mark").first().click();
  await app.value("900101300126").getByRole("switch").click();
  await expect.poll(() => darkness(after, inValue)).toBeLessThan(0.7);

  // An area is painted on the page before, and the picture of the one after has it.
  const signature: [number, number] = [0.27, 0.51];
  await drag(app, before, [0.1, 0.44], [0.42, 0.58]);
  await expect(after.locator("[data-area]")).toHaveCount(1);
  await expect.poll(() => darkness(after, signature)).toBe(1);
  expect(await darkness(before, signature)).toBeLessThan(0.7);
  await expect(app.page.getByTestId("area-menu")).toHaveCount(1);

  // One of the two alone; areas are painted there as well.
  await app.page.getByRole("button", { name: "После", exact: true }).click();
  await expect(before).toHaveCount(0);
  await drag(app, after, [0.6, 0.7], [0.8, 0.8]);
  await expect(after.locator("[data-area]")).toHaveCount(2);
  await app.page.getByRole("button", { name: "До", exact: true }).click();
  await expect(after).toHaveCount(0);
  await expect(before.locator("[data-area]")).toHaveCount(2);
});

/** How much of the picture is black around a place: 0 to 1. */
const darkness = (sheet: Locator, [x, y]: [number, number]) =>
  sheet.locator("img").evaluate(
    (image: HTMLImageElement, [x, y]) => {
      const canvas = document.createElement("canvas");
      [canvas.width, canvas.height] = [image.naturalWidth, image.naturalHeight];
      const context = canvas.getContext("2d")!;
      context.drawImage(image, 0, 0);
      const { data } = context.getImageData(x! * canvas.width - 10, y! * canvas.height - 3, 20, 6);
      let black = 0;
      for (let i = 0; i < data.length; i += 4) if (data[i]! + data[i + 1]! + data[i + 2]! < 90) black += 1;
      return black / (data.length / 4);
    },
    [x, y],
  );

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

// A code that can be read, and one with its middle torn out.
const CODES_PDF = `
import sys, numpy, pymupdf, zxingcpp
d = pymupdf.open()
page = d.new_page()
page.insert_htmlbox((60, 30, 540, 90), "<p>Счёт на оплату услуг за март. Отсканируйте код или оплатите в отделении банка.</p>" * 3)
made = zxingcpp.create_barcode("https://pay.example.kz/invoice?id=2041", zxingcpp.BarcodeFormat.QRCode)
code = numpy.array(zxingcpp.write_barcode_to_image(made, scale=8), dtype=numpy.uint8)
torn, n = code.copy(), len(code)
torn[n // 3 : 5 * n // 6, n // 3 : 5 * n // 6] = 255
for x, pixels in ((60, code), (300, torn)):
    picture = pymupdf.Pixmap(pymupdf.csGRAY, n, n, pixels.tobytes(), False)
    page.insert_image((x, 100, x + 150, 250), pixmap=picture)
d.save(sys.argv[1])
`;

const MIDDLES = `
import json, sys, pymupdf
picture = pymupdf.open(sys.argv[1])[0].get_pixmap()
print(json.dumps([picture.pixel(135, 175), picture.pixel(375, 185)]))
`;

// Forty pages; a value on every third.
const MANY_PAGES = `
import sys, pymupdf
d = pymupdf.open()
for n in range(40):
    who = "ИИН 900101300126" if n % 3 == 0 else "без данных"
    rest = "<p>Стороны исполняют обязательства надлежащим образом и в срок.</p>" * 14
    d.new_page().insert_htmlbox((60, 40, 540, 780), f"<h3>Приложение {n + 1}</h3><p>Исполнитель, {who}, оказывает услуги.</p>" + rest)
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
