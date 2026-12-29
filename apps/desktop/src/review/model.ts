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

/** Whether the export replaces a detection as things stand: a suggestion only once approved. */
export function isHidden(entity: DetectedEntity): boolean {
  return entity.status === "approved" || (entity.status === "pending" && !entity.suggestion);
}

/** Why a person should look at a value themselves. */
export type Doubt = "suggestion" | "conflict" | "unread" | "low";

/** What the engine calls the finder of a QR code that it could not read. */
const UNREAD_CODE = "qr_code_unread";

/** Below this, the best detection of a value is a guess (a number with no label, say). */
const SURE = 0.6;

/** One value of the document: every detection that shares a placeholder. */
export interface ValueGroup {
  key: string;
  type: string;
  /** The spelling shown for it. */
  label: string;
  /** Its other spellings ("Петра Примерова"). */
  variants: string[];
  entities: DetectedEntity[]; // in the order given
  hidden: "all" | "some" | "none";
  /** Set while nobody has decided on it. */
  doubt: Doubt | null;
}

const spaced = (text: string) => text.split(/\s+/).filter(Boolean).join(" ");

/** A detection's text for a person: on one line, and a word broken over a line whole. */
function spelling(e: DetectedEntity): string {
  const text = e.original_text.replace(/(?<=[\p{L}\p{N}][-\u2010\u2011])[^\S\n]*\n\s*(?=[\p{L}\p{N}])/gu, "");
  return spaced(text === e.original_text ? text : (e.whole_text ?? text));
}

export function groupKey(e: DetectedEntity): string {
  const value = e.suggested_replacement || spaced(e.original_text);
  // A suggestion is another question than what was found, even of the same value.
  return `${e.entity_type}|${e.suggestion ? "?" : ""}|${value}`;
}

/** The document's values, the most frequent first. */
export function valueGroups(entities: readonly DetectedEntity[]): ValueGroup[] {
  const map = new Map<string, DetectedEntity[]>();
  for (const e of entities) {
    const key = groupKey(e);
    const list = map.get(key);
    if (list === undefined) map.set(key, [e]);
    else list.push(e);
  }
  const groups = [...map].map(([key, list]): ValueGroup => {
    const spellings = new Map<string, number>();
    for (const e of list) {
      const text = spelling(e);
      spellings.set(text, (spellings.get(text) ?? 0) + 1);
    }
    const type = list[0].entity_type;
    // "ТОО «Альфа»" says more than "Альфа"; a name is best in its usual form.
    const [label, ...variants] = [...spellings]
      .sort((a, b) =>
        type === "ORGANIZATION" ? b[0].length - a[0].length : b[1] - a[1] || b[0].length - a[0].length,
      )
      .map(([text]) => text);
    const hidden = list.filter(isHidden).length;
    const undecided = list.every((e) => e.status === "pending");
    return {
      key,
      type,
      label,
      variants,
      entities: list,
      hidden: hidden === 0 ? "none" : hidden === list.length ? "all" : "some",
      doubt: !undecided
        ? null
        : list[0].suggestion
          ? "suggestion"
          : list.some((e) => e.conflict)
            ? "conflict"
            : list.some((e) => e.recognizer === UNREAD_CODE)
              ? "unread"
              : Math.max(...list.map((e) => e.score)) < SURE
                ? "low"
                : null,
    };
  });
  return groups.sort((a, b) => b.entities.length - a.entities.length);
}

/** A piece of a block as the recipient would see it. */
export interface AfterPiece {
  text: string;
  /** Where the piece was in the block's text (UTF-16). */
  start: number;
  end: number;
  entity: DetectedEntity | null; // null: text left as it is
}

/** The engine's order when detections overlap (engine/core/detection/conflicts.py). */
const METHOD_RANK: Record<string, number> = {
  manual: 5,
  pattern_validated: 4,
  pattern: 3,
  context: 2,
  ner: 1,
  propagated: 0,
};

function stronger(a: DetectedEntity, b: DetectedEntity): DetectedEntity {
  const order =
    (METHOD_RANK[a.detection_method] ?? 0) - (METHOD_RANK[b.detection_method] ?? 0) ||
    a.score - b.score ||
    a.end - a.start - (b.end - b.start);
  return order >= 0 ? a : b;
}

/** What the engine writes for a blacked-out value, whatever its length. */
export const BLACKOUT = "█████";

/**
 * A block with its hidden values replaced, as the export does it: overlapping ones become
 * one replacement. `whole`: a QR code, which is painted over if anything in it is hidden.
 * A preview: the export itself is checked by the engine.
 */
export function afterPieces(
  text: string,
  entities: readonly DetectedEntity[],
  mode: "placeholder" | "blackout",
  whole = false,
): AfterPiece[] {
  if (whole) {
    const hidden = entities.filter(isHidden);
    const entity = hidden.length > 0 ? hidden.reduce(stronger) : null;
    return [{ text: entity === null ? text : BLACKOUT, start: 0, end: text.length, entity }];
  }
  const at = utf16Index(text);
  const spans = entities
    .filter(isHidden)
    .map((entity) => ({ entity, start: at(entity.start), end: at(entity.end) }))
    .filter((s) => s.end > s.start)
    .sort((a, b) => a.start - b.start || b.end - a.end);
  const merged: typeof spans = [];
  for (const span of spans) {
    const last = merged[merged.length - 1];
    if (last !== undefined && span.start < last.end) {
      last.end = Math.max(last.end, span.end);
      last.entity = stronger(last.entity, span.entity);
    } else {
      merged.push({ ...span });
    }
  }
  const pieces: AfterPiece[] = [];
  let from = 0;
  const plain = (to: number) => {
    if (to > from) pieces.push({ text: text.slice(from, to), start: from, end: to, entity: null });
  };
  for (const { entity, start, end } of merged) {
    plain(start);
    const shown = mode === "blackout" ? BLACKOUT : replacementOf(entity);
    pieces.push({ text: shown, start, end, entity });
    from = end;
  }
  plain(text.length);
  return pieces;
}

/**
 * The text of a PDF block with the line ends of its paragraphs as spaces, so that it
 * flows in a narrow column. A line clearly shorter than the longest one (a heading, an
 * address, the end of a paragraph) keeps its end. Every character keeps its place.
 */
export function flowing(text: string): string {
  const lines = text.split("\n");
  if (lines.length < 2) return text;
  const full = Math.max(...lines.map((line) => line.length)) * 0.7;
  return lines
    .map((line, i) => (i === lines.length - 1 ? line : line + (line.length >= full ? " " : "\n")))
    .join("");
}

const WORD = /[\p{L}\p{N}]/u;

/** `[start, end)` without the spaces around it and out to whole words: the engine marks
 * whole words only. */
export function wholeWords(text: string, start: number, end: number): [number, number] {
  while (start < end && /\s/.test(text[start])) start++;
  while (end > start && /\s/.test(text[end - 1])) end--;
  if (start === end) return [start, end];
  while (start > 0 && WORD.test(text[start]) && WORD.test(text[start - 1])) start--;
  while (end < text.length && WORD.test(text[end - 1]) && WORD.test(text[end])) end++;
  return [start, end];
}

/** Any text a person chose to hide: the category of what no other category covers. */
export const OTHER = "OTHER";

/** Found as a picture, never marked in a text. */
export const QR_CODE = "QR_CODE";

/** Whether a block is a QR code: there is no text to replace, it is painted over whole. */
export const isCode = (kind: Block["kind"]): boolean => kind === "code" || kind === "unread_code";

/** The longest text the engine takes as one marked by hand. */
export const MAX_VALUE = 5000;

/** A selection longer than this is a passage, not a name or a number. */
const PASSAGE = 60;

/** The category to offer for a selected text: `usual` for what may be a value. */
export function categoryFor(value: string, usual: string): string {
  return value.length > PASSAGE ? OTHER : usual;
}

/** A text for a row or a message, cut to about `length` characters. */
export function short(text: string, length = 80): string {
  return text.length > length ? `${text.slice(0, length).trimEnd()}…` : text;
}

// A word broken over a line after a hyphen: its own one, or one that is there for the line.
const HYPHEN = "-\u2010\u2011";
const LINE_END = "(?:[^\\S\\r\\n]*\\r?\\n\\s*)";
const BROKEN = `(?:[${HYPHEN}\u00ad]${LINE_END})?`;
/** A longer text is a passage: the expression has a limit. */
export const BROKEN_UP_TO = 200;

/** A word as an expression that finds it broken, too. */
function whole(word: string): string {
  const letters = Array.from(word);
  return letters
    .map((letter, i) => {
      const own = letter.replace(/[.*+?^${}()|[\]\\]/, "\\$&");
      const next = letters[i + 1] ?? "";
      if (HYPHEN.includes(letter) && WORD.test(letters[i - 1] ?? "") && WORD.test(next)) return `${own}${LINE_END}?`;
      return /\p{L}/u.test(letter) && /\p{L}/u.test(next) ? own + BROKEN : own;
    })
    .join("");
}

/** How often a value stands in the blocks, as the engine looks for it: as whole words;
 * OTHER in any case, and right against the next sentence too. */
export function occurrences(blocks: readonly Block[], value: string, type: string): number {
  const words = value.split(/\s+/).filter(Boolean);
  if (words.length === 0) return 0;
  const plain = (word: string) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const escaped = words.map(value.length > BROKEN_UP_TO ? plain : whole).join("\\s+");
  const other = type === OTHER;
  const before = !other || /^[\p{L}\p{N}]/u.test(words[0]) ? "(?<![\\p{L}\\p{N}])" : "";
  const after = !other || /[\p{L}\p{N}]$/u.test(words[words.length - 1]) ? "(?![\\p{L}\\p{N}])" : "";
  const pattern = new RegExp(`${before}${escaped}${after}`, other ? "giu" : "gu");
  return blocks.reduce((n, block) => n + (block.text.match(pattern)?.length ?? 0), 0);
}
