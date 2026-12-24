// What the window says about the models outside the application (the model pack,
// ADR 0027), from the engine's health.

import type { Health } from "./api/types.ts";
import { t } from "./strings.ts";

export interface ModelLine {
  color: "success" | "warning" | "danger";
  text: string;
}

export function modelLines(models: Health["models"]): ModelLine[] {
  const ner: ModelLine =
    models.ner === "verified"
      ? { color: "success", text: t.models.nerVerified }
      : models.ner === "missing"
        ? { color: "danger", text: t.models.nerMissing }
        : { color: "danger", text: t.models.nerDamaged };
  const ocr: ModelLine =
    models.ocr === "missing"
      ? { color: "warning", text: t.models.ocrMissing }
      : models.ocr === "damaged"
        ? { color: "danger", text: t.models.ocrDamaged }
        : models.tesseract
          ? { color: "success", text: t.models.ocrVerified }
          : { color: "warning", text: t.models.noTesseract };
  return [ner, ocr];
}

/** Whether analysis can run with the default settings: it needs the NER model. */
export function modelsReady(models: Health["models"]): boolean {
  return models.ner === "verified";
}
