import { join } from "node:path";

import { DOCUMENTS } from "./environment";
import { expect, test } from "./fixtures";

test("a category turned off is not looked for", async ({ app }) => {
  await app.go("Настройки");
  await app.page.getByLabel("IP-адреса").uncheck();
  await app.go("Главная");
  const card = await app.analyzed(join(DOCUMENTS, "contract.txt"), "contract.txt");
  await expect(card).toContainText("ИИН: 1");
  await expect(card).not.toContainText("IP-адреса");
});

test("the settings say where any other text is hidden", async ({ app }) => {
  await app.go("Настройки");
  const card = app.page.getByTestId("settings-categories");
  await expect(card).toContainText("Другое: любой текст");
  await expect(card.getByRole("checkbox", { name: "Другое" })).toHaveCount(0); // nothing to look for
});

test("settings survive a restart and can be reset", async ({ app }) => {
  await app.go("Настройки");
  await app.page.getByLabel("БИК").check();
  await app.page.getByRole("radio", { name: /Закрашивать/ }).check();
  await app.page.reload();
  await expect(app.page.getByText("Движок работает")).toBeVisible();
  await app.go("Настройки");
  await expect(app.page.getByLabel("БИК")).toBeChecked();
  await expect(app.page.getByRole("radio", { name: /Закрашивать/ })).toBeChecked();
  await app.page.getByRole("button", { name: "Как по умолчанию" }).click();
  await expect(app.page.getByLabel("БИК")).not.toBeChecked();
});

test("the export starts from the settings", async ({ app }) => {
  await app.go("Настройки");
  await app.page.getByRole("radio", { name: /Закрашивать/ }).check();
  await app.page.getByRole("radio", { name: "Не экспортировать" }).check();
  await app.go("Главная");
  const card = await app.analyzed(join(DOCUMENTS, "contract.txt"), "contract.txt");
  await card.getByRole("button", { name: "Экспорт", exact: true }).click();
  await expect(app.page.getByRole("radio", { name: /Закрашивать/ })).toBeChecked();
  await expect(app.page.getByRole("radio", { name: "Не экспортировать" })).toBeChecked();
});

test("the models card says what is installed and installs a pack", async ({ app }) => {
  const page = app.page;
  await app.drop(join(DOCUMENTS, "contract.txt"));
  await expect(page.getByTestId("documents")).toContainText("contract.txt");
  await app.go("Настройки");
  const card = page.getByTestId("settings-models");
  await expect(card).toContainText("Распознавание имён (XLM-R)");
  await page.evaluate(() => {
    (window as unknown as Record<string, unknown>).__openReply = "/models/pack.tar";
  });
  await card.getByRole("button", { name: "Установить из файла…" }).click();
  await expect(card).toContainText("движок перезапустится");
  await card.getByRole("button", { name: "Установить", exact: true }).click();
  await expect(page.getByTestId("settings-models-result")).toHaveText(
    "Модели установлены, движок перезапущен.",
  );
  const asked = await page.evaluate(() => (window as unknown as Record<string, unknown>).__installAsked);
  expect(asked).toBe("/models/pack.tar");
  // The restarted engine has forgotten the session's documents: so has the window.
  await app.go("Главная");
  await expect(page.getByTestId("documents")).toHaveCount(0);
});

test("a refused pack is reported", async ({ app }) => {
  const page = app.page;
  await app.go("Настройки");
  await page.evaluate(() => {
    const w = window as unknown as Record<string, unknown>;
    w.__openReply = "/models/other.tar";
    w.__installError = "error: the models were not installed: the pack is incomplete";
  });
  const card = page.getByTestId("settings-models");
  await card.getByRole("button", { name: "Установить из файла…" }).click();
  await card.getByRole("button", { name: "Установить", exact: true }).click();
  await expect(page.getByTestId("settings-models-result")).toContainText(
    "Модели не установлены: error: the models were not installed: the pack is incomplete",
  );
});
