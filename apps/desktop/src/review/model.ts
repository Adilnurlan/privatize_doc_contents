// The review's logic, kept apart from the components (and tested with `npm test`).
import type { Block, BlockOrigin, DetectedEntity, ReviewStatus } from "../api/types.ts";

/**
 * The engine counts offsets in code points; JavaScript strings index UTF-16 units. A
 * function from one to the other for `text` (the identity when they agree).
 */
export function utf16Index(text: string): (codePoint: number) => number {
  if (!/[\uD800-\uDFFF]/.test(text)) return (cp) => Math.min(cp, text.length);
  const offsets: number[] = [0];
  for (const char of text) offsets.push(offsets[offsets.length - 1] + char.length);
  return (cp) => offsets[Math.min(Math.max(cp, 0), offsets.length - 1)];
}

/** A piece of a block's text and the detections covering it (none for plain text). */
export interface Segment {
  text: string;
  entities: DetectedEntity[];
}

/** A block's text cut where detections start and end; overlapping ones share pieces. */
export function segments(text: string, entities: readonly DetectedEntity[]): Segment[] {
  if (entities.length === 0) return [{ text, entities: [] }];
  const at = utf16Index(text);
  const spans = entities
    .map((entity) => ({ entity, start: at(entity.start), end: at(entity.end) }))
    .filter((s) => s.end > s.start);
  const cuts = [...new Set([0, text.length, ...spans.flatMap((s) => [s.start, s.end])])].sort(
    (a, b) => a - b,
  );
  spans.sort((a, b) => a.start - b.start);
  const result: Segment[] = [];
  let next = 0; // first span not yet active
  let active: typeof spans = [];
  for (let i = 0; i + 1 < cuts.length; i++) {
    const [from, to] = [cuts[i], cuts[i + 1]];
    while (next < spans.length && spans[next].start <= from) active.push(spans[next++]);
    active = active.filter((s) => s.end > from);
    const covering = active.filter((s) => s.start <= from && s.end >= to).map((s) => s.entity);
    const last = result[result.length - 1];
    if (covering.length === 0 && last !== undefined && last.entities.length === 0) {
      last.text += text.slice(from, to);
    } else {
      result.push({ text: text.slice(from, to), entities: covering });
    }
  }
  return result;
}

const RANK: Record<ReviewStatus, number> = { pending: 0, approved: 1, rejected: 2 };

/** Which of several overlapping detections a piece of text shows: the one to decide. */
export function primary(entities: readonly DetectedEntity[]): DetectedEntity | undefined {
  return [...entities].sort(
    (a, b) =>
      RANK[a.status] - RANK[b.status] ||
      Number(a.suggestion) - Number(b.suggestion) ||
      a.end - a.start - (b.end - b.start),
  )[0];
}

/** Detections in reading order: by block, then by position. */
export function inDocumentOrder(
  entities: readonly DetectedEntity[],
  blocks: readonly Block[],
): DetectedEntity[] {
  const order = new Map(blocks.map((b, i) => [b.id, i]));
  return [...entities].sort(
    (a, b) =>
      (order.get(a.block_id) ?? 0) - (order.get(b.block_id) ?? 0) ||
      a.start - b.start ||
      a.end - b.end,
  );
}

export type Tab = "found" | "suggestions";

export interface Filter {
  tab: Tab;
  type: string | null;
  status: ReviewStatus | null;
}

export function matches(entity: DetectedEntity, filter: Filter): boolean {
  return (
    entity.suggestion === (filter.tab === "suggestions") &&
    (filter.type === null || entity.entity_type === filter.type) &&
    (filter.status === null || entity.status === filter.status)
  );
}

export interface Counts {
  pending: number;
  approved: number;
  rejected: number;
  suggestions: number;
}

/** Suggestions are counted apart: they are kept unless approved. */
export function counts(entities: readonly DetectedEntity[]): Counts {
  const result: Counts = { pending: 0, approved: 0, rejected: 0, suggestions: 0 };
  for (const e of entities) {
    if (e.suggestion && e.status === "pending") result.suggestions++;
    else result[e.status]++;
  }
  return result;
}

/** What replaces the value on export (a placeholder; blackout ignores it). */
export function replacementOf(entity: DetectedEntity): string {
  return entity.replacement_override ?? entity.suggested_replacement;
}

/**
 * The detections that share an entity's placeholder: the same value, wherever it is.
 * A new replacement goes to all of them, so one value keeps one replacement.
 */
export function samePlaceholder(
  entities: readonly DetectedEntity[],
  entity: DetectedEntity,
): DetectedEntity[] {
  if (entity.suggested_replacement === "") return [entity];
  return entities.filter(
    (e) =>
      e.entity_type === entity.entity_type &&
      e.suggested_replacement === entity.suggested_replacement,
  );
}

export const MAX_REPLACEMENT = 200;

const squash = (s: string) => s.toLocaleLowerCase().replace(/\s+/g, " ").trim();

/** Words this long or longer are a telling part of a value ("ТОО", "ул." are not). */
const TELLING_WORD = 4;

function words(text: string): string[] {
  return text.toLocaleLowerCase().match(/[\p{L}\p{N}]+/gu) ?? [];
}

/**
 * Why a replacement cannot be used, or null. One holding the value, or a telling word
 * of it (a first name, a digit group), would leave it in the exported file.
 */
export function replacementProblem(
  replacement: string,
  group: readonly DetectedEntity[],
): "too_long" | "contains_value" | null {
  if (replacement.length > MAX_REPLACEMENT) return "too_long";
  const text = squash(replacement);
  if (text === "") return null;
  const own = new Set(words(text));
  const leaks = group.some(
    (e) =>
      text.includes(squash(e.original_text)) ||
      words(e.original_text).some((w) => w.length >= TELLING_WORD && own.has(w)),
  );
  return leaks ? "contains_value" : null;
}

/** Where a block is, in the file's own terms, or null for a plain paragraph. */
export function originParts(origin: BlockOrigin): {
  page?: number;
  sheet?: string;
  cell?: string;
} {
  const parts: { page?: number; sheet?: string; cell?: string } = {};
  if (origin.page !== null) parts.page = origin.page;
  if (origin.sheet !== null) parts.sheet = origin.sheet;
  if (origin.cell !== null) parts.cell = origin.cell;
  return parts;
}
