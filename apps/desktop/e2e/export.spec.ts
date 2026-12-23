import { existsSync, readFileSync, rmSync } from "node:fs";
import { join } from "node:path";

import { DOCUMENTS, OUTPUT } from "./environment";
import { expect, test, type App } from "./fixtures";

const VALUES = ["Айгерим Тестова", "900101300123", "+7 701 000 12 34", "aigerim.test@example.kz"];

async function exportScreen(app: App, file: string) {
  const card = await app.analyzed(join(DOCUMENTS, file), file);
  await card.getByRole("button", { name: "Экспорт", exact: true }).click();
  await expect(app.page.getByTestId("export-state")).toBeVisible();
}

function output(name: string): string {
  const path = join(OUTPUT, name);
  rmSync(path, { force: true });
  return path;
}

test("an export writes a verified copy and shows its report", async ({ app }) => {
  await exportScreen(app, "contract.txt");
  const run = app.page.getByRole("button", { name: "Экспортировать" });
  await expect(run).toBeDisabled(); // nowhere to save yet
  const target = output("contract.anonymized.txt");
  const asked = await app.saveTo(target);
  expect(asked.defaultPath).toBe(join(DOCUMENTS, "contract.anonymized.txt"));
  await run.click();

  await expect(app.page.getByTestId("export-done")).toContainText("Проверка экспорта пройдена");
  await expect(app.page.getByTestId("report-verdict")).toHaveText("Проверка экспорта пройдена");
  await expect(app.page.getByTestId("report")).toContainText("Ни одна находка не проверена человеком");
  const written = readFileSync(target, "utf-8");
  for (const value of VALUES) expect(written).not.toContain(value);
  expect(written).toContain("[KZ_IIN_001]");
  expect(written).toContain("Northwind Example"); // a suggestion nobody approved is kept
});

test("blackout leaves no placeholders", async ({ app }) => {
  await exportScreen(app, "contract.txt");
  await app.page.getByRole("radio", { name: /Закрашивать/ }).check();
  const target = output("contract.blackout.txt");
  await app.saveTo(target);
  await app.page.getByRole("button", { name: "Экспортировать" }).click();
  await expect(app.page.getByTestId("export-done")).toBeVisible();
  const written = readFileSync(target, "utf-8");
  expect(written).toContain("█");
  expect(written).not.toContain("[KZ_IIN_001]");
  for (const value of VALUES) expect(written).not.toContain(value);
});

test("the source is never overwritten", async ({ app }) => {
  await exportScreen(app, "contract.txt");
  await app.saveTo(join(DOCUMENTS, "contract.txt"));
  await expect(app.page.getByText("Нельзя сохранить поверх исходного документа.")).toBeVisible();
  await expect(app.page.getByRole("button", { name: "Экспортировать" })).toBeDisabled();
});

test("unreviewed detections can refuse the export", async ({ app }) => {
  await exportScreen(app, "contract.txt");
  await app.page.getByRole("radio", { name: "Не экспортировать" }).check();
  await app.saveTo(output("refused.txt"));
  await expect(app.page.getByTestId("export-state")).toContainText("экспорт невозможен");
  await expect(app.page.getByRole("button", { name: "Экспортировать" })).toBeDisabled();
});

test("a decision after an export makes its report stale", async ({ app }) => {
  await exportScreen(app, "contract.txt");
  await app.saveTo(output("contract.stale.txt"));
  await app.page.getByRole("button", { name: "Экспортировать" }).click();
  await expect(app.page.getByTestId("report")).toBeVisible();

  await app.page.getByRole("button", { name: "Перейти к проверке" }).click();
  await app.mark("10.20.30.40").click();
  await app.page.getByRole("button", { name: "Не заменять" }).click();
  await expect(app.mark("10.20.30.40")).toHaveAttribute("data-status", "rejected");
  await app.page.getByRole("button", { name: "К экспорту" }).click();
  await expect(app.page.getByTestId("export-state")).toBeVisible();
  await expect(app.page.getByTestId("report")).toHaveCount(0);
});

test("content that cannot be inspected needs an explicit allowance", async ({ app }) => {
  await exportScreen(app, "scan.pdf");
  await expect(app.page.getByText("Содержимое, которое нельзя проверить")).toBeVisible();
  await expect(app.page.getByText(/Сканы без текстового слоя на странице \d/)).toBeVisible();
  const target = output("scan.anonymized.pdf");
  await app.saveTo(target);
  const run = app.page.getByRole("button", { name: "Экспортировать" });
  await expect(run).toBeDisabled();
  await app.page.getByLabel("Экспортировать, оставив это содержимое как есть").check();
  await run.click();

  await expect(app.page.getByTestId("export-done")).toContainText("оставлено в файле как есть");
  await expect(app.page.getByTestId("report-not_inspected")).toContainText("Сканы без текстового слоя");
  await expect(app.page.getByTestId("report-changed")).toContainText("метаданные XMP");
  expect(existsSync(target)).toBe(true);
});
