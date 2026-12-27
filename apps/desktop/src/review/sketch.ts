// A page of a text, very small: grey lines where words are, a grid for a table, and what
// will be hidden in another colour. Not a picture of the page: Word alone could make one.
import type { Part, Row } from "./layout.ts";
import type { ShownBlock as Block } from "./look.ts";

/** Two numbers, start and end, in characters of a block's text. */
export type Range = readonly [start: number, end: number];

/** Paths for an SVG of WIDTH × HEIGHT. */
export interface Sketch {
  words: string;
  grid: string;
  found: string;
}

export const WIDTH = 100;
export const HEIGHT = 141;
const EDGE = 10;
const ROOM = WIDTH - 2 * EDGE;
const LETTERS = 88; // of a full line
const LINE = 2.2;
const GAP = 1.2; // between paragraphs

interface Line {
  start: number;
  length: number;
}

/** Cut by the number of letters, as nearly as a sketch needs. */
function linesOf(text: string, letters: number): Line[] {
  const lines: Line[] = [];
  let start = 0;
  for (const whole of text.split("\n")) {
    for (let at = 0; at === 0 || at < whole.length; at += letters) {
      lines.push({ start: start + at, length: Math.min(letters, whole.length - at) });
    }
    start += whole.length + 1;
  }
  return lines;
}

export function sketch(part: Part, hidden: (block: Block) => readonly Range[]): Sketch {
  type Bar = [x: number, y: number, width: number, height: number];
  const [words, grid, found]: Bar[][] = [[], [], []];
  let y = 0;

  /** One block's lines from `top` down; the place below them. */
  const write = (block: Block, x: number, top: number, room: number): number => {
    if (block.picture !== undefined) {
      const width = Math.min(block.picture.width / 5, room);
      const height = block.picture.shown ? width * block.picture.ratio : LINE;
      grid.push([x, top, width, height]);
      return top + height;
    }
    const letters = Math.max(3, Math.floor((LETTERS * room) / ROOM));
    const letter = room / letters;
    const ranges = hidden(block);
    const lines = linesOf(block.text, letters);
    lines.forEach(({ start, length }, i) => {
      const line = top + i * LINE;
      if (length > 0) words.push([x, line + 0.6, length * letter, LINE - 1.2]);
      for (const [from, to] of ranges) {
        const [a, b] = [Math.max(from, start), Math.min(to, start + length)];
        if (a < b) found.push([x + (a - start) * letter, line, Math.max((b - a) * letter, 3), LINE]);
      }
    });
    return top + lines.length * LINE;
  };

  for (const piece of part.pieces) {
    if (piece.kind === "text") {
      for (const block of piece.chunks.flatMap((chunk) => chunk.items)) y = write(block, EDGE, y, ROOM) + GAP;
      continue;
    }
    const { columns, head, chunks } = piece.table;
    const total = columns.reduce((n, c) => n + c.share, 0);
    const edges = [EDGE];
    for (const column of columns) edges.push(edges[edges.length - 1] + (ROOM * column.share) / total);
    const rows: Row[] = [...(head ? [head] : []), ...chunks.flatMap((chunk) => chunk.items)];
    for (const row of rows) {
      let end = y + LINE;
      for (const cell of row.cells) {
        const [left, right] = [edges[cell.at], edges[cell.at + cell.columns]];
        let top = y + 0.8;
        for (const block of cell.blocks) top = write(block, left + 1, top, Math.max(right - left - 2, 2));
        end = Math.max(end, top);
      }
      end += 0.8;
      grid.push([EDGE, y, ROOM, 0.3], ...edges.map((x): Bar => [x, y, 0.3, end - y]));
      y = end;
    }
    grid.push([EDGE, y, ROOM, 0.3]);
    y += GAP;
  }

  // More than fits, by this guess at the lines: closer together.
  const scale = Math.min(1, (HEIGHT - 2 * EDGE) / Math.max(y, 1));
  const round = (n: number) => Math.round(n * 100) / 100;
  const path = (bars: Bar[]) =>
    bars
      .map(([x, top, w, h]) => `M${round(x)} ${round(EDGE + top * scale)}h${round(w)}v${round(h * scale)}h${-round(w)}z`)
      .join("");
  return { words: path(words), grid: path(grid), found: path(found) };
}
