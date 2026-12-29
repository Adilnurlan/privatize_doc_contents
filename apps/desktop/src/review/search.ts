// Search in the text of a document, kept apart from the components (and tested with
// `npm test`). It finds parts of words in any case, and must not say "no such text" of a
// text that is there: е finds ё, "-" any dash, a space any space or line end, and a word
// broken over a line is found whole.
import type { Block, DetectedEntity, PageArea, Place } from "../api/types.ts";
import { onPage } from "./areas.ts";
import { BROKEN_UP_TO, isCode, isHidden, utf16Index } from "./model.ts";

/** A shorter text stands everywhere. */
export const LEAST_SEARCH = 2;
/** More places than this are not looked at one by one; the engine takes as many. */
export const MOST_HITS = 2000;

/** `start` to `end` of a block's text (UTF-16). */
export interface HitPiece {
  block: string;
  start: number;
  end: number;
}

/** One place of the text looked for; several pieces when it runs over blocks. */
export type Hit = readonly HitPiece[];

export interface Found {
  hits: readonly Hit[];
  more: boolean; // there are others than these
}

/** The text of all blocks as one, made once for a document. */
export interface SearchText {
  text: string;
  blocks: readonly Block[];
  starts: readonly number[]; // of each block in `text`
  numbers: ReadonlyMap<string, number>; // of the blocks, by id
}

export function searchText(blocks: readonly Block[]): SearchText {
  const starts: number[] = [];
  let at = 0;
  for (const block of blocks) {
    starts.push(at);
    at += block.text.length + 1;
  }
  const numbers = new Map(blocks.map((b, i) => [b.id, i]));
  return { text: blocks.map((b) => b.text).join("\n"), blocks, starts, numbers };
}

// Written in more than one way: any of a set finds all of it.
const DASH = "[\\-\\u2010-\\u2014\\u2212]";
const ALIKE = ["[её]", DASH, '["«»“”„]', "['‘’ʼ]"].map((set) => ({ set, has: new RegExp(set, "i") }));
// Inside a word: a hyphen at the end of a line, or one shown only there.
const BROKEN = "(?:\\u00ad\\s*|[-\\u2010\\u2011]\\s*\\n\\s*)?";

function pattern(query: string): RegExp {
  const whole = query.length > BROKEN_UP_TO; // a passage: the expression has a limit
  const letter = (char: string) => {
    const set = ALIKE.find(({ has }) => has.test(char))?.set;
    if (set === undefined) return char.replace(/[.*+?^${}()|[\]\\/]/, "\\$&");
    return set === DASH && !whole ? `${set}(?:\\s*\\n\\s*)?` : set;
  };
  const words = query.split(/\s+/).filter(Boolean).map((word) => Array.from(word, letter).join(whole ? "" : BROKEN));
  return new RegExp(words.join("\\s+"), "giu");
}

const NOTHING: Found = { hits: [], more: false };

/** Every place of `query`, in reading order. */
export function search({ text, blocks, starts }: SearchText, query: string, most = MOST_HITS): Found {
  if (query.trim().length < LEAST_SEARCH) return NOTHING;
  const hits: Hit[] = [];
  let block = 0;
  for (const match of text.matchAll(pattern(query))) {
    if (hits.length === most) return { hits, more: true };
    const [start, end] = [match.index, match.index + match[0].length];
    while (block + 1 < starts.length && starts[block + 1] <= start) block++;
    const pieces: HitPiece[] = [];
    for (let i = block; i < starts.length && starts[i] < end; i++) {
      const from = Math.max(start - starts[i], 0);
      const to = Math.min(end - starts[i], blocks[i].text.length);
      if (from < to) pieces.push({ block: blocks[i].id, start: from, end: to });
    }
    if (pieces.length > 0) hits.push(pieces);
  }
  return { hits, more: false };
}

/** A hit in one block; `index` is its number among all hits. */
export interface BlockHit {
  index: number;
  start: number;
  end: number;
}

export function hitsByBlock(hits: readonly Hit[]): Map<string, BlockHit[]> {
  const result = new Map<string, BlockHit[]>();
  hits.forEach((hit, index) => {
    for (const { block, start, end } of hit) {
      const list = result.get(block);
      if (list === undefined) result.set(block, [{ index, start, end }]);
      else list.push({ index, start, end });
    }
  });
  return result;
}

/** `start` to `end` of a block cut where hits start and end; `hit` is null between them. */
export function cutAtHits(start: number, end: number, hits: readonly BlockHit[]) {
  const pieces: { start: number; end: number; hit: number | null }[] = [];
  let done = start;
  for (const { index, start: from, end: to } of hits) {
    if (to <= done) continue;
    if (from >= end) break;
    if (from > done) pieces.push({ start: done, end: from, hit: null });
    pieces.push({ start: Math.max(from, done), end: Math.min(to, end), hit: index });
    done = Math.min(to, end);
  }
  if (done < end) pieces.push({ start: done, end, hit: null });
  return pieces;
}

/** What becomes of a place in the exported file, as things stand. */
export type HitState = "hidden" | "partly" | "kept";

const TELLING = /[\p{L}\p{N}]/u;

/** The state of each hit. `places` are where the hits are on the pages, once known: a
 * painted area hides what is under it. */
export function hitStates(
  hits: readonly Hit[],
  blocks: readonly Block[],
  entities: readonly DetectedEntity[],
  areas: readonly PageArea[] = [],
  places: readonly (readonly Place[])[] = [],
): HitState[] {
  const hidden = new Map<string, DetectedEntity[]>();
  for (const e of entities) {
    if (!isHidden(e)) continue;
    const list = hidden.get(e.block_id);
    if (list === undefined) hidden.set(e.block_id, [e]);
    else list.push(e);
  }
  const wanted = new Set(hits.flatMap((hit) => hit.map((piece) => piece.block)));
  const texts = new Map<string, { text: string; spans: [number, number][] }>();
  for (const block of blocks) {
    if (!wanted.has(block.id)) continue;
    const own = hidden.get(block.id) ?? [];
    const at = utf16Index(block.text);
    // A QR code is painted over whole if anything in it is hidden.
    const spans: [number, number][] =
      own.length > 0 && isCode(block.kind) ? [[0, block.text.length]] : own.map((e) => [at(e.start), at(e.end)]);
    texts.set(block.id, { text: block.text, spans });
  }
  return hits.map((hit, index) => {
    if (areas.length > 0 && painted(places[index] ?? [], areas)) return "hidden";
    let [gone, left] = [0, 0];
    // The quotes around a hidden name say nothing; a text of signs only is taken as it is.
    const signs = !hit.some(({ block, start, end }) => TELLING.test(texts.get(block)!.text.slice(start, end)));
    for (const { block, start, end } of hit) {
      const { text, spans } = texts.get(block)!;
      const near = spans.filter(([from, to]) => from < end && to > start);
      for (let i = start; i < end; i++) {
        if (signs ? /\s/.test(text[i]) : !TELLING.test(text[i])) continue;
        if (near.some(([from, to]) => from <= i && i < to)) gone++;
        else left++;
      }
    }
    return gone === 0 ? "kept" : left === 0 ? "hidden" : "partly";
  });
}

/** Whether areas lie on every line of a hit, from its first letter to its last. */
function painted(places: readonly Place[], areas: readonly PageArea[]): boolean {
  return (
    places.length > 0 &&
    places.every(({ page, x, y, width, height }) =>
      areas.some(
        (a) =>
          onPage(a, page) &&
          a.x <= x + 0.001 &&
          a.x + a.width >= x + width - 0.001 &&
          // The room above and below the letters need not be covered.
          a.y <= y + 0.25 * height &&
          a.y + a.height >= y + 0.75 * height,
      ),
    )
  );
}

const BEFORE = 24;
const AFTER = 36;

/** A hit with a few words around it, on one line. */
export function excerpt({ text, blocks, starts, numbers }: SearchText, hit: Hit) {
  const [first, last] = [hit[0], hit[hit.length - 1]];
  const [one, other] = [numbers.get(first.block)!, numbers.get(last.block)!];
  const [own, end] = [blocks[one].text, blocks[other].text];
  const line = (s: string) => s.replace(/\s+/g, " ");
  const match = line(text.slice(starts[one] + first.start, starts[other] + last.end));

  let before = line(own.slice(Math.max(0, first.start - 4 * BEFORE), first.start));
  if (before.length > BEFORE) {
    const space = before.indexOf(" ", before.length - BEFORE);
    before = `…${before.slice(space < 0 || space === before.length - 1 ? before.length - BEFORE : space + 1)}`;
  }
  let after = line(end.slice(last.end, last.end + 4 * AFTER));
  if (after.length > AFTER) {
    const space = after.lastIndexOf(" ", AFTER);
    after = `${after.slice(0, space <= 0 ? AFTER : space)}…`;
  }
  return { before, match, after };
}

/** The hit's pieces as the engine counts them, in code points. */
export function spansOf(hits: readonly Hit[], blocks: readonly Block[]) {
  const wanted = new Set(hits.flatMap((hit) => hit.map((piece) => piece.block)));
  const point = new Map<string, (index: number) => number>();
  for (const { id, text } of blocks) {
    if (wanted.has(id)) point.set(id, codePoints(text));
  }
  return hits.flatMap((hit, index) =>
    hit.map(({ block, start, end }) => ({
      hit: index,
      span: { block_id: block, start: point.get(block)!(start), end: point.get(block)!(end) },
    })),
  );
}

/** From UTF-16 indexes to code points: `utf16Index` the other way round. */
function codePoints(text: string): (index: number) => number {
  if (!/[\uD800-\uDFFF]/.test(text)) return (index) => index;
  const points = new Uint32Array(text.length + 1);
  let [at, count] = [0, 0];
  for (const char of text) {
    points.fill(count, at, at + char.length);
    at += char.length;
    count++;
  }
  points[text.length] = count;
  return (index) => points[index];
}
