// The window as the tests see it: the page with a stand-in for the Tauri bridge, the
// engine's token, and helpers for the dialogs and screens.
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { test as base, expect, type Locator, type Page } from "@playwright/test";

import { ENGINE_PORT, HOME, WEB_ORIGIN } from "./environment";

/**
 * Stands in for what the Rust side gives the window: the engine's connection, its exit
 * code, the event plugin (file drops), the two dialogs and the model installer. Anything else is an error,
 * so a new command the window starts using cannot go unnoticed.
 */
function installBridge({ token, port }: { token: string; port: number }) {
  type Callback = (message: unknown) => void;
  const callbacks = new Map<number, Callback>();
  const listeners = new Map<string, number[]>();
  let next = 1;
  const w = window as unknown as Record<string, unknown>;
  w.__TAURI_EVENT_PLUGIN_INTERNALS__ = { unregisterListener() {} };
  w.__TAURI_INTERNALS__ = {
    metadata: {
      currentWindow: { label: "main" },
      currentWebview: { windowLabel: "main", label: "main" },
    },
    transformCallback(callback: Callback) {
      const id = next++;
      callbacks.set(id, callback);
      return id;
    },
    unregisterCallback(id: number) {
      callbacks.delete(id);
    },
    async invoke(command: string, args: Record<string, unknown>) {
      switch (command) {
        case "engine_connection":
          return { base_url: `http://127.0.0.1:${port}/api/v1`, token };
        case "engine_exit_code":
          return null;
        case "plugin:event|listen": {
          const event = args.event as string;
          listeners.set(event, [...(listeners.get(event) ?? []), args.handler as number]);
          return args.handler;
        }
        case "plugin:event|unlisten":
          return null;
        case "plugin:window|set_theme":
          w.__frameTheme = args.value;
          return null;
        case "plugin:dialog|open":
          return w.__openReply ?? null;
        case "install_models":
          // The engine's installer and the restart are the application's (tested in
          // Rust and Python); here only what the window asks and shows.
          w.__installAsked = args.path;
          if (w.__installError) throw w.__installError;
          return "installed";
        case "plugin:dialog|save":
          w.__saveAsked = args.options;
          return w.__saveReply ?? null;
        default:
          throw new Error(`unexpected command ${command}`);
      }
    },
  };
  // What Tauri does when files are dragged over the window.
  w.__emit = (event: string, payload: unknown) => {
    for (const id of listeners.get(event) ?? []) callbacks.get(id)?.({ event, id, payload });
  };
}

export class App {
  constructor(readonly page: Page) {}

  async go(screen: "Главная" | "Проверка" | "Экспорт" | "Восстановление" | "Настройки") {
    await this.page.getByRole("navigation").getByRole("button", { name: screen }).click();
  }

  /** Choose files in the (stand-in) open dialog. */
  async choose(...paths: string[]) {
    await this.page.evaluate((reply) => {
      (window as unknown as Record<string, unknown>).__openReply = reply;
    }, paths);
    await this.page.getByRole("button", { name: "Выбрать файлы" }).click();
  }

  /** Drop files on the window, as Tauri reports it. */
  async drop(...paths: string[]) {
    const position = { x: 100, y: 100 };
    await this.emit("tauri://drag-enter", { paths, position });
    await expect(this.page.getByTestId("drop-zone")).toHaveAttribute("data-over", "true");
    await this.emit("tauri://drag-drop", { paths, position });
  }

  async emit(event: string, payload: unknown) {
    await this.page.evaluate(
      ([name, body]) => (window as unknown as { __emit: (e: unknown, p: unknown) => void }).__emit(name, body),
      [event, payload] as const,
    );
  }

  /** Answer the next save dialog with `path`; returns what the window suggested. */
  async saveTo(path: string): Promise<{ defaultPath?: string }> {
    await this.page.evaluate((reply) => {
      (window as unknown as Record<string, unknown>).__saveReply = reply;
    }, path);
    await this.page.getByRole("button", { name: "Выбрать…" }).click();
    return this.page.evaluate(
      () => (window as unknown as { __saveAsked: { defaultPath?: string } }).__saveAsked,
    );
  }

  card(name: string): Locator {
    return this.page.getByTestId("document-card").filter({ hasText: name });
  }

  /** Add a document on the dashboard and wait for its analysis. */
  async analyzed(path: string, name: string): Promise<Locator> {
    await this.choose(path);
    const card = this.card(name);
    await expect(card.getByTestId("document-summary")).toBeVisible();
    return card;
  }

  mark(text: string): Locator {
    return this.page.locator("mark", { hasText: text });
  }
}

export const test = base.extend<{ app: App }>({
  app: async ({ page }, use) => {
    const token = readFileSync(join(HOME, "api-token"), "utf-8").trim();
    // Every request of the window goes to the window's own server or to the engine.
    const outside: string[] = [];
    page.on("request", (request) => {
      const url = new URL(request.url());
      const allowed =
        url.origin === WEB_ORIGIN ||
        url.origin === `http://127.0.0.1:${ENGINE_PORT}` ||
        url.protocol === "data:";
      if (!allowed) outside.push(url.origin);
    });
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(String(error)));
    await page.addInitScript(installBridge, { token, port: ENGINE_PORT });
    await page.goto("/");
    await expect(page.getByText("Движок работает")).toBeVisible();
    await use(new App(page));
    expect(outside, "requests outside this computer").toEqual([]);
    expect(errors, "errors in the window").toEqual([]);
  },
});

export { expect };
