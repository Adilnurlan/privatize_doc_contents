import assert from "node:assert/strict";
import { test } from "node:test";

import { categories, DEFAULT_SETTINGS, parseSettings } from "./settings.ts";

test("stored settings are read back", () => {
  const raw = JSON.stringify({
    entities: ["PERSON", "KZ_IIN"],
    known: ["PERSON", "KZ_IIN", "BIC"],
    mode: "blackout",
    pending: "fail",
    mappingDays: 7,
  });
  assert.deepEqual(parseSettings(raw), {
    entities: ["PERSON", "KZ_IIN"],
    known: ["PERSON", "KZ_IIN", "BIC"],
    mode: "blackout",
    pending: "fail",
    mappingDays: 7,
  });
});

/** The categories looked for with these settings stored. */
const lookedFor = (stored: object, defaults: string[]) =>
  categories(parseSettings(JSON.stringify(stored)), defaults);

test("a category that came with an update is on, one that was turned off stays off", () => {
  const stored = { entities: ["PERSON", "KZ_IIN"], known: ["PERSON", "KZ_IIN", "IP_ADDRESS"] };
  assert.deepEqual(lookedFor(stored, ["PERSON", "KZ_IIN", "IP_ADDRESS"]), ["PERSON", "KZ_IIN"]);
  assert.deepEqual(lookedFor(stored, ["PERSON", "KZ_IIN", "IP_ADDRESS", "NEW_ONE"]), [
    "PERSON",
    "KZ_IIN",
    "NEW_ONE",
  ]);
  // On although the engine does not look for it by default: the person's choice.
  assert.deepEqual(lookedFor({ entities: ["BIC"], known: ["BIC", "PERSON"] }, ["PERSON"]), ["BIC"]);
  // Nothing chosen: the engine's defaults, whatever they are.
  assert.equal(lookedFor({}, ["PERSON", "NEW_ONE"]), null);
  assert.equal(lookedFor({ entities: null, known: ["PERSON"] }, ["PERSON"]), null);
});

test("a list from before what there was to choose from was kept", () => {
  const defaults = ["IP_ADDRESS", "PERSON", "QR_CODE", "VEHICLE_CERTIFICATE", "VEHICLE_PLATE", "VIN"];
  const vehicles = ["VEHICLE_CERTIFICATE", "VEHICLE_PLATE", "VIN"];
  // Saved by 0.10.2: the vehicles are new.
  assert.deepEqual(lookedFor({ entities: ["PERSON"] }, defaults), ["PERSON", ...vehicles]);
  // Saved by 0.10.3: the two other ones were turned off there.
  assert.deepEqual(lookedFor({ entities: ["PERSON", "VIN"] }, defaults), ["PERSON", "VIN"]);
  assert.deepEqual(lookedFor({ entities: ["PERSON", "VIN"] }, [...defaults, "NEW_ONE"]), [
    "PERSON",
    "VIN",
    "NEW_ONE",
  ]);
  // Kept, but unreadable.
  assert.deepEqual(lookedFor({ entities: ["PERSON"], known: ["x;"] }, defaults), ["PERSON", ...vehicles]);
});

test("missing, broken or odd settings fall back to the defaults", () => {
  assert.deepEqual(parseSettings(null), DEFAULT_SETTINGS);
  assert.deepEqual(parseSettings("{"), DEFAULT_SETTINGS);
  assert.deepEqual(parseSettings("[]"), DEFAULT_SETTINGS);
  assert.deepEqual(
    parseSettings(JSON.stringify({ entities: ["person; drop"], mode: "x", pending: 1 })),
    DEFAULT_SETTINGS,
  );
  for (const days of [0, 366, 1.5, "30", null]) {
    assert.equal(parseSettings(JSON.stringify({ mappingDays: days })).mappingDays, 30);
  }
  assert.equal(parseSettings("{}").mappingDays, 30); // settings saved before mappings existed
  assert.equal(parseSettings(JSON.stringify({ entities: [] })).entities, null);
});
