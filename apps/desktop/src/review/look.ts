// How the text of a DOCX or XLSX looks in the review: the engine's formatting, made ready
// for drawing. Kept apart from the components, and tested with `npm test`.
import type { Block, BlockFormat, BlockOrigin, Formatting } from "../api/types.ts";
import { isCode, utf16Index } from "./model.ts";

/** A picture in the text, drawn like a block of its own. */
export interface ShownPicture {
  number: number; // from 1, as the engine counts them
  part: string | null;
  shown: boolean;
  width: number; // pixels
  ratio: number; // height to width
  align: BlockFormat["align"];
}

export interface ShownBlock extends Block {
  picture?: ShownPicture;
}

const NOWHERE: BlockOrigin = {
  page: null, about_page: null, part: null, sheet: null, cell: null, row: null, column: null,
  row_span: null, column_span: null, table: null, paragraph: null, field: null,
};

// Pixels. A point is taken as one: a column is narrower than a page of paper.
const LEAST = 24;
const MOST = 460;

/** The blocks with the pictures between them, and under a picture the QR codes in it. */
export function withPictures(blocks: Block[], formatting: Formatting): ShownBlock[] {
  const pictures = formatting.pictures ?? [];
  if (pictures.length === 0) return blocks;
  const codes = new Map<string, Block[]>(); // by image part, until a picture shows them
  for (const block of blocks) {
    const part = isCode(block.kind) ? block.origin.part : null;
    if (part !== null) codes.set(part, [...(codes.get(part) ?? []), block]);
  }
  const moved = new Set<string>();
  const before = new Map<string | undefined, ShownBlock[]>();
  pictures.forEach((picture, i) => {
    const block: ShownBlock = {
      id: `picture ${i + 1}`,
      kind: "picture",
      text: "",
      origin: { ...NOWHERE, ...picture.origin },
      picture: {
        number: i + 1,
        part: picture.part ?? null,
        shown: picture.shown ?? true,
        width: Math.round(Math.min(Math.max(picture.width ?? MOST, LEAST), MOST)),
        ratio: picture.ratio ?? 0,
        align: picture.align,
      },
    };
    const list = before.get(picture.before) ?? [];
    before.set(picture.before, list);
    list.push(block);
    for (const code of codes.get(picture.part ?? "") ?? []) {
      list.push({ ...code, origin: { ...block.origin, part: code.origin.part } }); // on its page, in its cell
      moved.add(code.id);
    }
    codes.delete(picture.part ?? ""); // the same picture may be there again
  });
  const shown = blocks.flatMap((block) => [...(before.get(block.id) ?? []), ...(moved.has(block.id) ? [] : [block])]);
  return [...shown, ...(before.get(undefined) ?? [])];
}

/** A piece of text that looks the same throughout; `style` holds class names. */
export interface Styled {
  text: string;
  style: string;
}

const STYLES = ["bold", "italic", "underline", "strike"] as const;

/** `start` to `end` of a text (UTF-16 indexes) cut where its look changes. */
export function styled(text: string, start: number, end: number, spans: BlockFormat["spans"] = []): Styled[] {
  if (spans.length === 0) return [{ text: text.slice(start, end), style: "" }];
  const at = utf16Index(text);
  const pieces: Styled[] = [];
  let done = start;
  const add = (to: number, style: string) => {
    if (to > done) pieces.push({ text: text.slice(done, to), style });
    done = Math.max(done, to);
  };
  for (const span of spans) {
    const [from, to] = [Math.max(at(span.start), start), Math.min(at(span.end), end)];
    if (from >= to) continue;
    add(from, "");
    add(to, STYLES.filter((name) => span[name]).join(" "));
  }
  add(end, "");
  return pieces;
}
