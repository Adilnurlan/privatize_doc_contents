import assert from "node:assert/strict";
import { test } from "node:test";

import { offlineStatus } from "./offline.ts";
import { t } from "./strings.ts";

test("offline without attempts is green and says which walls close the network", () => {
  const guard = offlineStatus({ offline: true, network_attempts: {}, sandboxed: false });
  assert.deepEqual(guard, { color: "success", label: t.engine.offline, hint: t.engine.offlineGuard });
  const both = offlineStatus({ offline: true, network_attempts: {}, sandboxed: true });
  assert.equal(both.hint, t.engine.offlineSandbox);
});

test("a refused attempt turns the status into a warning with the count", () => {
  const status = offlineStatus({
    offline: true,
    network_attempts: { connect: 2, lookup: 1 },
    sandboxed: true,
  });
  assert.equal(status.color, "warning");
  assert.equal(status.label, "Попыток выйти в сеть: 3 (заблокированы)");
});

test("an engine without the guard is a warning", () => {
  const status = offlineStatus({ offline: false, network_attempts: {}, sandboxed: true });
  assert.deepEqual(status, { color: "warning", label: t.engine.online });
});
