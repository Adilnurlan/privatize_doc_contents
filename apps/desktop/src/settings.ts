// The user's settings: preferences only, never document content. Kept in the window's
// local storage (on this computer), so they survive a restart; documents do not.
import { useCallback, useState } from "react";

export type Mode = "placeholder" | "blackout";
export type PendingPolicy = "redact" | "fail";

export interface Settings {
  /** Categories to look for; null: the engine's defaults. */
  entities: string[] | null;
  /** What there was to choose from when `entities` was chosen; null: not kept. */
  known: string[] | null;
  mode: Mode;
  pending: PendingPolicy;
  /** How long a mapping saved at export is kept, in days (engine: 1 to 365). */
  mappingDays: number;
}

export const DEFAULT_MAPPING_DAYS = 30;
export const MAX_MAPPING_DAYS = 365;

export const DEFAULT_SETTINGS: Settings = {
  entities: null,
  known: null,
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

// Up to 0.10.3 only the chosen categories were kept, not what there was to choose from.
const UP_TO_0_10_2 = [
  "ADDRESS", "BIC", "DATE_OF_BIRTH", "EMAIL_ADDRESS", "IP_ADDRESS", "KZ_BIN", "KZ_IBAN",
  "KZ_ID_CARD", "KZ_IIN", "KZ_PASSPORT", "ORGANIZATION", "PAYMENT_CARD", "PERSON",
  "PHONE_NUMBER", "QR_CODE", "RU_BANK_ACCOUNT", "RU_INN", "RU_OGRN", "RU_PASSPORT", "RU_SNILS",
];
const NEW_IN_0_10_3 = ["VEHICLE_CERTIFICATE", "VEHICLE_PLATE", "VIN"];

/**
 * Categories to look for, given the engine's defaults; null: exactly those. A category
 * that came with an update was never turned off by the person: it is on if the engine
 * looks for it by default. Otherwise its values would stay in the files without a word.
 */
export function categories({ entities, known }: Settings, defaults: string[]): string[] | null {
  if (entities === null) return null;
  const chosenIn0103 = NEW_IN_0_10_3.some((type) => entities.includes(type));
  const seen = new Set([
    ...entities,
    ...(known ?? (chosenIn0103 ? [...UP_TO_0_10_2, ...NEW_IN_0_10_3] : UP_TO_0_10_2)),
  ]);
  return [...entities, ...defaults.filter((type) => !seen.has(type))];
}

const KEY = "privacy-engine.settings.v1";
const TYPE = /^[A-Z][A-Z0-9_]{1,40}$/;

function typeList(value: unknown): string[] | null {
  return Array.isArray(value) &&
    value.length > 0 &&
    value.length <= 64 &&
    value.every((e) => typeof e === "string" && TYPE.test(e))
    ? (value as string[])
    : null;
}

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
  const entities = typeList(v.entities);
  return {
    entities,
    known: entities === null ? null : typeList(v.known),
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
