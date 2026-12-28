import { join } from "node:path";

import { DOCUMENTS, OUTSIDE } from "./environment";
import { expect, test } from "./fixtures";

test("the header says the engine runs with the network blocked", async ({ app }) => {
  await expect(app.page.getByTestId("offline-status")).toHaveText("Офлайн: сеть заблокирована");
});

test("a chosen document is analysed and summarised", async ({ app }) => {
  await app.choose(join(DOCUMENTS, "contract.txt"));
  const card = app.card("contract.txt");
  await expect(card.getByTestId("document-summary")).toBeVisible();
  await expect(card).toContainText("ИИН: 1");
  await expect(card).toContainText("Телефоны: 1");
  await expect(card).toContainText("Эл. почта: 1");
  await expect(card).toContainText("ждут проверки");
});

test("a dropped document is analysed", async ({ app }) => {
  await app.drop(join(DOCUMENTS, "contract.txt"));
  await expect(app.card("contract.txt").getByTestId("document-summary")).toBeVisible();
  await expect(app.page.getByTestId("drop-zone")).toHaveAttribute("data-over", "false");
});

test("what cannot be read is explained, in Russian", async ({ app }) => {
  await app.choose(
    join(DOCUMENTS, "broken.pdf"),
    join(DOCUMENTS, "folder.txt"),
    join(DOCUMENTS, "missing.txt"),
    join(OUTSIDE, "outside.txt"),
  );
  await expect(app.card("broken.pdf")).toContainText("повреждён или его формат не поддерживается");
  await expect(app.card("folder.txt")).toContainText("Это не файл");
  await expect(app.card("missing.txt")).toContainText("Файл не найден");
  await expect(app.card("outside.txt")).toContainText("Движок читает только файлы");
});

test("a document with a password says what to do", async ({ app }) => {
  await app.choose(join(DOCUMENTS, "locked.pdf"));
  const card = app.card("locked.pdf");
  await expect(card).toContainText("Документ защищён паролем");
  await expect(card).toContainText("сохраните копию без пароля");
  await expect(card).not.toContainText("повреждён");
});

test("a removed document is gone from the list and the engine", async ({ app }) => {
  const card = await app.analyzed(join(DOCUMENTS, "contract.txt"), "contract.txt");
  const removed = app.page.waitForResponse(
    (r) => r.request().method() === "DELETE" && r.url().includes("/documents/"),
  );
  await card.getByRole("button", { name: "Убрать" }).click();
  expect((await removed).status()).toBe(204);
  await expect(app.page.getByTestId("document-card")).toHaveCount(0);
});
