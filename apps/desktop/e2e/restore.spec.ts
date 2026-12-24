import { existsSync, readFileSync, readdirSync, rmSync } from "node:fs";
import { join } from "node:path";

import { DOCUMENTS, HOME, KEY_FILE, OUTPUT } from "./environment";
import { expect, test, type App } from "./fixtures";

const IIN = "900101300123";
const NAME = "Айгерим Тестова";

async function exportWithMapping(app: App, target: string) {
  const card = await app.analyzed(join(DOCUMENTS, "contract.txt"), "contract.txt");
  await card.getByRole("button", { name: "Экспорт", exact: true }).click();
  rmSync(target, { force: true });
  await app.saveTo(target);
  await app.page.getByLabel(/Сохранить таблицу соответствия/).check();
  await app.page.getByRole("button", { name: "Экспортировать" }).click();
  await expect(app.page.getByTestId("export-done")).toBeVisible();
  await expect(app.page.getByTestId("export-mapping")).toBeVisible();
}

test("a saved mapping puts the originals back into an AI's answer", async ({ app }) => {
  const target = join(OUTPUT, "contract.mapping.txt");
  await exportWithMapping(app, target);
  const written = readFileSync(target, "utf-8");
  expect(written).toContain("[KZ_IIN_001]");
  expect(written).not.toContain(IIN);
  // Nothing next to the output: the mapping is in the engine's store only.
  expect(readdirSync(OUTPUT).filter((f) => f.startsWith("contract.mapping"))).toEqual([
    "contract.mapping.txt",
  ]);
  expect(existsSync(KEY_FILE)).toBe(true); // the test key, never the system's keychain
  const store = readFileSync(join(HOME, "mappings.sqlite3"));
  expect(store.includes(Buffer.from(IIN))).toBe(false);
  expect(store.includes(Buffer.from("contract.txt"))).toBe(false);

  await app.go("Восстановление");
  await app.page.getByRole("combobox", { name: "Таблица соответствия" }).click();
  await app.page.getByRole("option", { name: /contract\.txt/ }).first().click();
  await app.page
    .getByLabel("Ответ ИИ")
    .fill("Исполнитель [PERSON_001], ИИН [KZ_IIN_001]. Ещё [EMAIL_ADDRESS_099].");
  await app.page.getByRole("button", { name: "Восстановить" }).click();
  const result = app.page.getByLabel("Текст с исходными значениями");
  await expect(result).toHaveValue(new RegExp(`ИИН ${IIN}\\.`));
  await expect(result).toHaveValue(new RegExp(NAME));
  await expect(app.page.getByTestId("restore-unknown")).toContainText("[EMAIL_ADDRESS_099]");
});

test("a blackout cannot save a mapping", async ({ app }) => {
  const card = await app.analyzed(join(DOCUMENTS, "contract.txt"), "contract.txt");
  await card.getByRole("button", { name: "Экспорт", exact: true }).click();
  const box = app.page.getByLabel(/Сохранить таблицу соответствия/);
  await expect(box).toBeEnabled();
  await app.page.getByRole("radio", { name: /Закрашивать/ }).check();
  await expect(box).toBeDisabled();
  await expect(box).not.toBeChecked();
});

test("every mapping can be deleted from the settings", async ({ app }) => {
  await exportWithMapping(app, join(OUTPUT, "contract.mapping2.txt"));
  await app.go("Настройки");
  const section = app.page.getByTestId("settings-mappings");
  await expect(section).toContainText("только для тестов");
  await section.getByRole("button", { name: "Удалить все соответствия" }).click();
  await section.getByRole("button", { name: "Да, удалить всё" }).click();
  await expect(app.page.getByTestId("settings-mappings-result")).toContainText("Ключ шифрования удалён");
  expect(existsSync(KEY_FILE)).toBe(false);
  await app.go("Восстановление");
  await expect(app.page.getByTestId("restore-none")).toBeVisible();
});

test("the retention is a setting", async ({ app }) => {
  await app.go("Настройки");
  const days = app.page.getByLabel("Сколько хранить, дней (1–365)");
  await days.fill("400");
  await expect(app.page.getByText("Введите целое число от 1 до 365.")).toBeVisible();
  await days.fill("7");
  await app.go("Главная");
  const card = await app.analyzed(join(DOCUMENTS, "contract.txt"), "contract.txt");
  await card.getByRole("button", { name: "Экспорт", exact: true }).click();
  await expect(app.page.getByText(/зашифрованной, 7 дней/)).toBeVisible();
});
