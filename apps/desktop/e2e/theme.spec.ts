import type { Page } from "@playwright/test";

import { expect, test } from "./fixtures";

// The computer is in dark mode; the window is light until the person switches.
test.use({ colorScheme: "dark" });

/** The page and the system's frame around it have the same theme. */
async function expectTheme(page: Page, theme: "light" | "dark") {
  await expect(page.locator("html")).toHaveAttribute("data-joy-color-scheme", theme);
  await expect
    .poll(() => page.evaluate(() => (window as unknown as Record<string, unknown>).__frameTheme))
    .toBe(theme);
}

async function restart(page: Page) {
  await page.reload();
  await expect(page.getByText("Движок работает")).toBeVisible();
}

test("the window is light on a dark computer, whatever an earlier version stored", async ({ app }) => {
  await expectTheme(app.page, "light");
  // 0.1.0 followed the system and left this in the window's storage.
  await app.page.evaluate(() => window.localStorage.setItem("joy-mode", "system"));
  await restart(app.page);
  await expectTheme(app.page, "light");
  await expect(app.page.locator("body")).toHaveCSS("background-color", "rgb(255, 255, 255)");
});

test("the button switches the theme, and the choice survives a restart", async ({ app }) => {
  const page = app.page;
  await page.getByRole("button", { name: "Включить тёмную тему" }).click();
  await expectTheme(page, "dark");
  await restart(page);
  await expectTheme(page, "dark");
  await page.getByRole("button", { name: "Включить светлую тему" }).click();
  await expectTheme(page, "light");
  await restart(page);
  await expectTheme(page, "light");
});
