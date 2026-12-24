// What the window says about the network, from the engine's health (ADR 0024).

import type { Health } from "./api/types.ts";
import { t } from "./strings.ts";

export interface OfflineStatus {
  color: "success" | "warning";
  label: string;
  hint?: string;
}

export function offlineStatus(
  health: Pick<Health, "offline" | "network_attempts" | "sandboxed">,
): OfflineStatus {
  if (!health.offline) {
    return { color: "warning", label: t.engine.online };
  }
  const attempts = Object.values(health.network_attempts).reduce((sum, n) => sum + n, 0);
  if (attempts > 0) {
    return { color: "warning", label: t.engine.attempts(attempts), hint: t.engine.attemptsHint };
  }
  return {
    color: "success",
    label: t.engine.offline,
    hint: health.sandboxed ? t.engine.offlineSandbox : t.engine.offlineGuard,
  };
}
