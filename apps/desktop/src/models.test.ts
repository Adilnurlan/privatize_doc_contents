import assert from "node:assert/strict";
import { test } from "node:test";

import { modelLines, modelsReady } from "./models.ts";
import { t } from "./strings.ts";

test("installed models are green", () => {
  const lines = modelLines({ ner: "verified", ocr: "verified", tesseract: true });
  assert.deepEqual(lines, [
    { color: "success", text: t.models.nerVerified },
    { color: "success", text: t.models.ocrVerified },
  ]);
  assert.ok(modelsReady({ ner: "verified", ocr: "missing", tesseract: false }));
});

test("without the NER model analysis cannot run, and the window says so", () => {
  const [ner] = modelLines({ ner: "missing", ocr: "missing", tesseract: false });
  assert.deepEqual(ner, { color: "danger", text: t.models.nerMissing });
  assert.equal(modelLines({ ner: "damaged", ocr: "verified", tesseract: true })[0]?.text, t.models.nerDamaged);
  assert.ok(!modelsReady({ ner: "damaged", ocr: "verified", tesseract: true }));
});

test("OCR needs both its models and the Tesseract program", () => {
  const line = (ocr: "verified" | "missing" | "damaged", tesseract: boolean) =>
    modelLines({ ner: "verified", ocr, tesseract })[1];
  assert.equal(line("verified", false)?.text, t.models.noTesseract);
  assert.equal(line("missing", true)?.text, t.models.ocrMissing);
  assert.equal(line("damaged", true)?.color, "danger");
});
