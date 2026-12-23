import assert from "node:assert/strict";
import { test } from "node:test";

import { DEFAULT_SETTINGS, parseSettings } from "./settings.ts";

test("stored settings are read back", () => {
  const raw = JSON.stringify({ entities: ["PERSON", "KZ_IIN"], mode: "blackout", pending: "fail" });
  assert.deepEqual(parseSettings(raw), {
    entities: ["PERSON", "KZ_IIN"],
    mode: "blackout",
    pending: "fail",
  });
});

test("missing, broken or odd settings fall back to the defaults", () => {
  assert.deepEqual(parseSettings(null), DEFAULT_SETTINGS);
  assert.deepEqual(parseSettings("{"), DEFAULT_SETTINGS);
  assert.deepEqual(parseSettings("[]"), DEFAULT_SETTINGS);
  assert.deepEqual(
    parseSettings(JSON.stringify({ entities: ["person; drop"], mode: "x", pending: 1 })),
    DEFAULT_SETTINGS,
  );
  assert.equal(parseSettings(JSON.stringify({ entities: [] })).entities, null);
});
