// The window in an ordinary browser (ADR 0043): the real command `privacy-engine web`, the
// page built for it and the installed Chrome. Nothing stands in for anything.
import { spawn, type ChildProcess } from "node:child_process";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { createInterface } from "node:readline";

import { test as base, expect, type Page } from "@playwright/test";

import {
  COMMAND_HOME,
  COMMAND_KEY_FILE,
  COMMAND_PORT,
  CONTRACT,
  DOCUMENTS,
  ENGINE,
  PAGE,
} from "./environment";
import { App } from "./fixtures";

const ORIGIN = `http://127.0.0.1:${COMMAND_PORT}`;
const VALUES = ["Айгерим Тестова", "900101300123", "+7 701 000 12 34", "aigerim.test@example.kz"];

class Command {
  private constructor(
    private readonly process: ChildProcess,
    /** The address it printed, which opens the window once. */
    readonly address: string,
  ) {}

  static async start(): Promise<Command> {
    const child = spawn(
      ENGINE,
      ["web", "--no-browser", "--port", String(COMMAND_PORT), "--page", PAGE],
      {
        stdio: ["ignore", "ignore", "pipe"],
        env: {
          ...process.env,
          PRIVACY_ENGINE_HOME: COMMAND_HOME,
          PRIVACY_ENGINE_KEY_FILE: COMMAND_KEY_FILE,
          PRIVACY_ENGINE_MODELS_DIR: process.env.E2E_MODELS,
          PRIVACY_ENGINE_NO_OCR: "1",
        },
      },
    );
    const said: string[] = [];
    for await (const line of createInterface({ input: child.stderr! })) {
      said.push(line);
      const address = /http:\/\/127\.0\.0\.1:\d+\/#\S+/.exec(line);
      if (address) return new Command(child, address[0]);
    }
    throw new Error(`the command did not start:\n${said.join("\n")}`);
  }

  /** Ctrl+C, and the engine is gone with the command. */
  async stop(): Promise<void> {
    if (this.process.exitCode === null && this.process.signalCode === null) {
      const exit = new Promise((resolve) => this.process.once("exit", resolve));
      this.process.kill("SIGINT");
      await exit;
    }
    await expect
      .poll(() => fetch(ORIGIN).then(() => "answers", () => "gone"), { timeout: 20_000 })
      .toBe("gone");
  }
}

const test = base.extend<{ command: Command; app: App }>({
  command: async ({}, use) => {
    const command = await Command.start();
    await use(command);
    await command.stop();
  },
  app: async ({ page, command }, use) => {
    const outside: string[] = [];
    page.on("request", (request) => {
      const url = new URL(request.url());
      if (url.origin !== ORIGIN && url.protocol !== "data:") outside.push(url.href);
    });
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(String(error)));
    page.on("console", (message) => {
      // What the page's policy refuses is said here.
      if (message.type() === "error") errors.push(message.text());
    });
    await page.goto(command.address);
    await expect(page.getByText("Движок работает")).toBeVisible();
    await use(new App(page));
    expect(outside, "requests to anything but the engine").toEqual([]);
    expect(errors, "errors in the page").toEqual([]);
  },
});

/** Choose a file as a person does: through the browser's own dialog. */
async function choose(page: Page, ...names: string[]) {
  const asked = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Выбрать файлы" }).click();
  await (await asked).setFiles(names.map((name) => join(DOCUMENTS, name)));
}

async function analyzed(app: App, name: string) {
  await choose(app.page, name);
  await expect(app.card(name).getByTestId("document-summary")).toBeVisible();
}

async function exported(app: App, name: string) {
  await app.card(name).getByRole("button", { name: "Экспорт", exact: true }).click();
  await app.page.getByRole("button", { name: "Экспортировать" }).click();
  await expect(app.page.getByTestId("export-done")).toContainText("Проверка экспорта пройдена");
}

/** Press "Скачать"; the saved file's name and content. */
async function fetched(page: Page): Promise<[string, Buffer]> {
  const saving = page.waitForEvent("download");
  await page.getByRole("button", { name: "Скачать" }).click();
  const saved = await saving;
  return [saved.suggestedFilename(), readFileSync(await saved.path())];
}

test("a document goes the whole way, and nothing of it stays on the disk", async ({ app }) => {
  const { page } = app;
  expect(page.url()).toBe(`${ORIGIN}/`); // the code is out of the address
  await expect(page.getByTestId("offline-status")).toHaveText("Офлайн: сеть заблокирована");
  await expect(page.getByTestId("browser-note")).toContainText("Расширения браузера");

  await analyzed(app, "contract.txt");
  await app.card("contract.txt").getByRole("button", { name: "Перейти к проверке" }).click();
  await app.value("10.20.30.40").getByRole("switch").click(); // this one is kept
  await expect(app.mark("10.20.30.40")).toHaveAttribute("data-status", "rejected");

  await app.go("Главная");
  await exported(app, "contract.txt");
  const [name, data] = await fetched(page);
  expect(name).toBe("contract.anonymized.txt");
  const text = data.toString("utf-8");
  for (const value of VALUES) expect(text).not.toContain(value);
  expect(text).toContain("[KZ_IIN_001]");
  expect(text).toContain("10.20.30.40");

  expect(await page.context().cookies()).toEqual([]);
  expect(readdirSync(COMMAND_HOME)).toEqual([]);
});

test("a file dropped on the page is analysed, and does not open in its place", async ({ app }) => {
  const files = await app.page.evaluateHandle((text) => {
    const transfer = new DataTransfer();
    transfer.items.add(new File([text], "Договор №7.txt", { type: "text/plain" }));
    return transfer;
  }, CONTRACT);
  const zone = app.page.getByTestId("drop-zone");
  await app.page.getByRole("heading", { name: "Главная" }).dispatchEvent("dragover", { dataTransfer: files });
  await expect(zone).toHaveAttribute("data-over", "true");
  await app.page.getByRole("heading", { name: "Главная" }).dispatchEvent("drop", { dataTransfer: files });
  await expect(zone).toHaveAttribute("data-over", "false");
  await expect(app.card("Договор №7.txt").getByTestId("document-summary")).toBeVisible();
});

test("a PDF is shown page by page and comes back as a PDF", async ({ app }) => {
  await choose(app.page, "scan.pdf", "broken.pdf", "locked.pdf");
  await expect(app.card("broken.pdf")).toContainText("повреждён или его формат не поддерживается");
  await expect(app.card("locked.pdf")).toContainText("Документ защищён паролем");
  await app.card("scan.pdf").getByRole("button", { name: "Перейти к проверке" }).click();
  // The pages are pictures: the page's policy must let them through.
  const picture = app.page.locator("img").first();
  await expect(picture).toBeVisible();
  await expect.poll(() => picture.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);

  await app.go("Экспорт");
  await app.page.getByLabel("Экспортировать, несмотря на это").check();
  await app.page.getByRole("button", { name: "Экспортировать" }).click();
  await expect(app.page.getByTestId("export-done")).toContainText("осталось в файле");
  const [name, data] = await fetched(app.page);
  expect(name).toBe("scan.anonymized.pdf");
  expect(data.subarray(0, 5).toString()).toBe("%PDF-");
});

test("a file made with other settings is not offered", async ({ app }) => {
  await analyzed(app, "contract.txt");
  await exported(app, "contract.txt");
  await app.page.getByRole("radio", { name: /Закрашивать/ }).check();
  await expect(app.page.getByRole("button", { name: "Скачать" })).toHaveCount(0);
  await app.page.getByRole("radio", { name: /Метками/ }).check(); // as it was made
  await expect(app.page.getByRole("button", { name: "Скачать" })).toBeVisible();

  await app.page.getByRole("radio", { name: /Закрашивать/ }).check();
  await app.page.getByRole("button", { name: "Экспортировать" }).click();
  const [, data] = await fetched(app.page);
  expect(data.toString("utf-8")).toContain("█");
  expect(data.toString("utf-8")).not.toContain("[KZ_IIN_001]");
});

test("the settings speak of the browser, and of no file to install", async ({ app }) => {
  await app.go("Настройки");
  const models = app.page.getByTestId("settings-models");
  await expect(models).toContainText("uv run python scripts/download_models.py");
  await expect(models.getByRole("button")).toHaveCount(0);
  await expect(app.page.getByText("Ключ доступа к движку есть только у этой вкладки")).toBeVisible();
});

test("the link opens one tab; a reload keeps it in, without the list", async ({ app, command }) => {
  await analyzed(app, "contract.txt");
  await app.page.reload();
  await expect(app.page.getByText("Движок работает")).toBeVisible();
  await expect(app.page.getByText("Документов пока нет.")).toBeVisible();

  for (const address of [ORIGIN, command.address]) {
    const other = await app.page.context().newPage();
    await other.goto(address);
    await expect(other.getByText("Эта страница открывается из терминала")).toBeVisible();
    await expect(other.getByRole("button", { name: "Выбрать файлы" })).toBeDisabled();
    await other.close();
  }
});

test("a stopped command is said, and a new link lets the same tab in again", async ({ page }) => {
  const first = await Command.start();
  await page.goto(first.address);
  await expect(page.getByText("Движок работает")).toBeVisible();
  await first.stop();
  await expect(page.getByText("команда privacy-engine web остановлена")).toBeVisible();

  const second = await Command.start();
  try {
    await expect(page.getByText("Эта страница открывается из терминала")).toBeVisible();
    await page.goto(second.address); // only what is after "#" differs: no reload
    await expect(page.getByText("Движок работает")).toBeVisible();
    expect(page.url()).toBe(`${ORIGIN}/`);
  } finally {
    await second.stop();
  }
});
