// Where the end-to-end tests keep their engine and documents, and how to reach them.
// One fixed folder under the system's temporary folder, prepared by playwright.config.ts.
import { realpathSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

export const REPOSITORY = resolve(import.meta.dirname, "..", "..", "..");
// The project's virtual environment: Windows keeps its programs in another folder.
const WINDOWS = process.platform === "win32";
const PROGRAMS = join(REPOSITORY, ".venv", WINDOWS ? "Scripts" : "bin");
export const PYTHON = join(PROGRAMS, WINDOWS ? "python.exe" : "python");
export const ENGINE = join(PROGRAMS, WINDOWS ? "privacy-engine.exe" : "privacy-engine");
export const ENGINE_PORT = 8799; // not the application's 8765: a running app is left alone
export const WEB_PORT = 1421; // not the application's 1420
export const WEB_ORIGIN = `http://localhost:${WEB_PORT}`;

const ROOT = join(realpathSync(tmpdir()), "privacy-engine-e2e");
export const HOME = join(ROOT, "home"); // the engine's data folder (its token)
// The storage key in a file instead of the system's keychain: the tests never touch it.
export const KEY_FILE = join(HOME, "storage-key");
export const DOCUMENTS = join(ROOT, "documents"); // what the engine may read and write
export const OUTPUT = join(ROOT, "output");
export const OUTSIDE = join(ROOT, "outside"); // a folder the engine may not touch

/** Invented content only. */
export const CONTRACT = [
  "Договор оказания услуг № 7-2026",
  "",
  "Заказчик: ТОО «Тестовая Альфа», БИН 120540012345.",
  "Исполнитель: Айгерим Тестова, ИИН 900101300123, тел. +7 701 000 12 34, почта aigerim.test@example.kz.",
  "Ответственный со стороны заказчика: Айгерим Тестова 😀 (каб. 12).",
  "",
  "Сервер отчётов: 10.20.30.40. Платёж через компанию Northwind Example.",
  "Контактное лицо: Пётр Примеров.",
  "",
].join("\n");
