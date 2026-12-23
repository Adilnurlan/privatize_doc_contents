import { join } from "node:path";

import { DOCUMENTS } from "./environment";
import { expect, test, type App } from "./fixtures";

async function review(app: App) {
  const card = await app.analyzed(join(DOCUMENTS, "contract.txt"), "contract.txt");
  await card.getByRole("button", { name: "Перейти к проверке" }).click();
  await expect(app.page.getByTestId("document-text")).toBeVisible();
}

test("detections are marked in the text, also after an emoji", async ({ app }) => {
  await review(app);
  for (const value of ["900101300123", "+7 701 000 12 34", "aigerim.test@example.kz"]) {
    await expect(app.mark(value)).toHaveAttribute("data-status", "pending");
  }
  // The second name follows an emoji (two UTF-16 units, one code point).
  await expect(app.mark("Айгерим Тестова")).toHaveCount(2);
  await expect(app.page.getByText("Автоматическое обнаружение может пропустить данные")).toBeVisible();
});

test("approving decides every occurrence and moves on", async ({ app }) => {
  await review(app);
  await app.mark("Айгерим Тестова").first().click();
  const details = app.page.getByTestId("entity-details");
  await expect(details.getByTestId("entity-value")).toHaveText("Айгерим Тестова");
  await details.getByRole("button", { name: "Заменять", exact: true }).click();
  for (const mark of await app.mark("Айгерим Тестова").all()) {
    await expect(mark).toHaveAttribute("data-status", "approved");
  }
  await expect(details.getByTestId("entity-value")).not.toHaveText("Айгерим Тестова");
  await expect(app.page.getByTestId("review-counts")).toContainText("будут заменены: 2");
});

test("a rejection can be undone", async ({ app }) => {
  await review(app);
  await app.mark("10.20.30.40").click();
  const details = app.page.getByTestId("entity-details");
  await details.getByRole("button", { name: "Не заменять" }).click();
  await expect(app.mark("10.20.30.40")).toHaveAttribute("data-status", "rejected");
  await app.mark("10.20.30.40").click();
  await details.getByRole("button", { name: "Вернуть" }).click();
  await expect(app.mark("10.20.30.40")).toHaveAttribute("data-status", "pending");
});

test("a replacement is checked, then given to every occurrence", async ({ app }) => {
  await review(app);
  await app.mark("Айгерим Тестова").first().click();
  const details = app.page.getByTestId("entity-details");
  await details.getByRole("button", { name: "Изменить" }).click();
  const field = details.getByLabel("Замена");
  await field.fill("[Айгерим]");
  await expect(details).toContainText("Замена не должна содержать значение или его часть.");
  await expect(details.getByRole("button", { name: "Сохранить" })).toBeDisabled();
  await field.fill("[ИСПОЛНИТЕЛЬ]");
  await details.getByRole("button", { name: "Сохранить" }).click();
  await expect(details.getByTestId("entity-replacement")).toHaveText("[ИСПОЛНИТЕЛЬ]");
  await app.mark("Айгерим Тестова").nth(1).click();
  await expect(details.getByTestId("entity-replacement")).toHaveText("[ИСПОЛНИТЕЛЬ]");
});

test("text selected in the document can be marked by hand", async ({ app }) => {
  await review(app);
  const text = app.page.getByTestId("document-text");
  await text.evaluate((root) => {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const at = node.textContent?.indexOf("каб. 12") ?? -1;
      if (at >= 0) {
        const range = document.createRange();
        range.setStart(node, at);
        range.setEnd(node, at + "каб. 12".length);
        window.getSelection()?.removeAllRanges();
        window.getSelection()?.addRange(range);
        return;
      }
    }
    throw new Error("text not found");
  });
  await text.dispatchEvent("mouseup");
  const form = app.page.getByTestId("manual-entity");
  await expect(form.getByLabel("Текст", { exact: true })).toHaveValue("каб. 12");
  await form.getByRole("button", { name: "Отметить" }).click();
  await expect(form).toContainText("Отмечено вхождений: 1");
  await expect(app.mark("каб. 12")).toHaveAttribute("data-status", "approved");

  await form.getByLabel("Текст", { exact: true }).fill("нет такого текста");
  await form.getByRole("button", { name: "Отметить" }).click();
  await expect(form).toContainText("Такого значения в тексте нет");
});

test("model suggestions are listed apart", async ({ app }) => {
  await review(app);
  await app.page.getByRole("tab", { name: /Предположения/ }).click();
  await expect(app.page.getByRole("tab", { name: /Предположения/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(app.page.getByText("Они остаются в документе как есть")).toBeVisible();
  await expect(app.page.getByTestId("entity-list")).toContainText("Northwind Example");
});
