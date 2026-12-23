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
