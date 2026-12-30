// End-to-end tests of the window against the real local API. Playwright cannot drive
// the Tauri window on macOS, so the tests open the same interface from the Vite server
// in Chrome, with a stand-in for the Tauri bridge (e2e/fixtures.ts), and the engine runs
// as it does for the application: on 127.0.0.1, with its token, offline.
import { execFileSync } from "node:child_process";
import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";

import { defineConfig } from "@playwright/test";

import {
  CONTRACT,
  DOCUMENTS,
  ENGINE,
  ENGINE_PORT,
  HOME,
  KEY_FILE,
  OUTPUT,
  OUTSIDE,
  PYTHON,
  REPOSITORY,
  WEB_ORIGIN,
  WEB_PORT,
} from "./e2e/environment";

/** The installed models, wherever the engine finds them for this user. */
function modelsDir(): string {
  const env = { ...process.env };
  delete env.PRIVACY_ENGINE_HOME;
  return execFileSync(
    PYTHON,
    ["-I", "-c", "from engine.models.registry import models_dir; print(models_dir())"],
    { cwd: REPOSITORY, env, encoding: "utf-8" },
  ).trim();
}

/** A fresh folder of invented documents. Once, in the runner (workers load this too). */
function prepare(): string {
  rmSync(join(HOME, ".."), { recursive: true, force: true });
  for (const dir of [HOME, DOCUMENTS, OUTPUT, OUTSIDE]) mkdirSync(dir, { recursive: true });
  writeFileSync(join(DOCUMENTS, "contract.txt"), CONTRACT);
  writeFileSync(join(DOCUMENTS, "broken.pdf"), "not a pdf");
  writeFileSync(join(OUTSIDE, "outside.txt"), CONTRACT);
  mkdirSync(join(DOCUMENTS, "folder.txt"));
  // A PDF with a scanned page, from the engine's own test builder.
  execFileSync(
    PYTHON,
    [
      "-c",
      "import sys; from tests.documents.pdf_builder import build_pdf; " +
        "open(sys.argv[1], 'wb').write(build_pdf(scanned_page=True))",
      join(DOCUMENTS, "scan.pdf"),
    ],
    { cwd: REPOSITORY },
  );
  // One that opens with a password only.
  execFileSync(PYTHON, [
    "-I",
    "-c",
    "import sys, pymupdf; d = pymupdf.open(); d.new_page(); " +
      "d.save(sys.argv[1], encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw='1', owner_pw='1')",
    join(DOCUMENTS, "locked.pdf"),
  ]);
  return modelsDir();
}

const models = process.env.TEST_WORKER_INDEX === undefined ? prepare() : "";

export default defineConfig({
  testDir: "e2e",
  // One engine for every test; each test opens its own documents.
  workers: 1,
  fullyParallel: false,
  timeout: 120_000,
  expect: { timeout: 60_000 }, // the first analysis loads the language models
  forbidOnly: true,
  reporter: [["list"]],
  use: {
    baseURL: WEB_ORIGIN,
    // The installed Chrome: no browser is downloaded.
    channel: process.env.E2E_BROWSER_CHANNEL ?? "chrome",
    viewport: { width: 1200, height: 800 },
    trace: "off",
    screenshot: "off",
  },
  webServer: [
    {
      command:
        `"${ENGINE}" serve --port ${ENGINE_PORT} --allow-dir "${DOCUMENTS}" ` +
        `--allow-dir "${OUTPUT}" --allow-origin ${WEB_ORIGIN}`,
      // Ready when it answers: 401 without the token.
      url: `http://127.0.0.1:${ENGINE_PORT}/api/v1/health`,
      // OCR off: the tests behave the same whether or not Tesseract is installed here
      // (the engine's own tests cover OCR).
      env: {
        // Windows' home folder. The temporary folder is in the user's AppData there, which
        // the engine keeps closed; the tests' documents are in it.
        USERPROFILE: HOME,
        PRIVACY_ENGINE_HOME: HOME,
        PRIVACY_ENGINE_MODELS_DIR: models,
        PRIVACY_ENGINE_NO_OCR: "1",
        PRIVACY_ENGINE_KEY_FILE: KEY_FILE,
      },
      reuseExistingServer: false,
      timeout: 120_000,
      stdout: "ignore",
      stderr: "pipe",
    },
    {
      command: `npx vite --port ${WEB_PORT} --strictPort`,
      url: WEB_ORIGIN,
      reuseExistingServer: false,
      timeout: 60_000,
      stdout: "ignore",
    },
  ],
});
