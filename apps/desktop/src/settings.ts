// The user's settings: preferences only, never document content. Kept in the window's
// local storage (on this computer), so they survive a restart; documents do not.
import { useCallback, useState } from "react";

export type Mode = "placeholder" | "blackout";
export type PendingPolicy = "redact" | "fail";

export interface Settings {
  /** Categories to look for; null: the engine's defaults. */
  entities: string[] | null;
  mode: Mode;
  pending: PendingPolicy;
  /** How long a mapping saved at export is kept, in days (engine: 1 to 365). */
  mappingDays: number;
}

export const DEFAULT_MAPPING_DAYS = 30;
export const MAX_MAPPING_DAYS = 365;

export const DEFAULT_SETTINGS: Settings = {
  entities: null,
  mode: "placeholder",
  pending: "redact",
  mappingDays: DEFAULT_MAPPING_DAYS,
};

/** A number of days the engine accepts, or null. */
export function mappingDays(value: unknown): number | null {
  return typeof value === "number" && Number.isInteger(value) && value >= 1 && value <= MAX_MAPPING_DAYS
    ? value
    : null;
}

const KEY = "privacy-engine.settings.v1";
const TYPE = /^[A-Z][A-Z0-9_]{1,40}$/;

/** Stored settings, checked field by field; anything odd falls back to the default. */
export function parseSettings(raw: string | null): Settings {
  let value: unknown;
  try {
    value = raw === null ? null : JSON.parse(raw);
  } catch {
    return DEFAULT_SETTINGS;
  }
  if (typeof value !== "object" || value === null) return DEFAULT_SETTINGS;
  const v = value as Record<string, unknown>;
  const entities =
    Array.isArray(v.entities) &&
    v.entities.length > 0 &&
    v.entities.length <= 64 &&
    v.entities.every((e) => typeof e === "string" && TYPE.test(e))
      ? (v.entities as string[])
      : null;
  return {
    entities,
    mode: v.mode === "blackout" ? "blackout" : "placeholder",
    pending: v.pending === "fail" ? "fail" : "redact",
    mappingDays: mappingDays(v.mappingDays) ?? DEFAULT_MAPPING_DAYS,
  };
}

function load(): Settings {
  try {
    return parseSettings(window.localStorage.getItem(KEY));
  } catch {
    return DEFAULT_SETTINGS;
  }
}

export function useSettings(): [Settings, (change: Partial<Settings>) => void] {
  const [settings, setSettings] = useState(load);
  const update = useCallback((change: Partial<Settings>) => {
    setSettings((current) => {
      const next = { ...current, ...change };
      try {
        window.localStorage.setItem(KEY, JSON.stringify(next));
      } catch {
        // storage unavailable: the settings last until the window closes
      }
      return next;
    });
  }, []);
  return [settings, update];
}
