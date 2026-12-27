// How a document's text is laid out on the screen: pages or sheets, paragraphs, and
// tables put back together from their cells. Kept apart from the components (and tested
// with `npm test`). A document may have a hundred thousand cells, so the result is cut
// into chunks, of which only those near the view are drawn.
import type { ShownBlock as Block } from "./look.ts";

/** A cell with text; `at` is the place of its column among the table's columns. */
export interface Cell {
  at: number;
  columns: number;
  rows: number; // of those shown
  blocks: Block[];
}

export interface Row {
  number: number;
  cells: Cell[];
}

export interface Column {
  letters: string;
  /** Its least width on screen, and its share of the room that is left, in pixels. */
  least: number;
  share: number;
}

export interface Table {
  /** The same for the pieces of one table: they scroll sideways together. */
  key: string;
  columns: Column[];
  /** A sheet has column letters and row numbers, a table of a text has not. */
  sheet: boolean;
  /** The first row, when it stays in view while a long table is scrolled. */
  head: Row | null;
  chunks: Chunk<Row>[];
}

export interface Chunk<T> {
  key: string;
  items: T[];
  /** About how high it is on screen, in pixels, until it is drawn. */
  height: number;
}

export type Piece = { kind: "text"; chunks: Chunk<Block>[] } | { kind: "table"; table: Table };

/** One page or sheet; a single part when the format has neither. */
export interface Part {
  key: string;
  page: number | null;
  about: boolean; // the page is only about right (DOCX)
  sheet: string | null;
  hidden: boolean; // a hidden sheet
  named: boolean; // a sheet whose name is among its pieces
  pieces: Piece[];
}

const CHUNK_ITEMS = 40;
const CHUNK_CELLS = 400;
const CHUNK_TEXT = 6000; // characters
/** A merged cell is not cut in two, unless it is longer than this. */
const LONGEST = 200;

/** A longer table keeps its first row in view, if that row is short enough for it. */
const LONG_TABLE = 12;
const HEAD_TEXT = 60;

const LETTER = 7.2; // pixels, about
const WIDE_LETTER = 8.8; // digits and capitals
const LINE = 22;
const SIDE = 480; // about how wide one of the two columns is

interface Options {
  /** Only the blocks it is true for, and in tables the rows that have one. */
  found?: ((id: string) => boolean) | null;
  /** The longest replacement in a block, in characters: its column has room for it. */
  longest?: (id: string) => number;
}

export function layout(blocks: readonly Block[], { found = null, longest = () => 0 }: Options = {}): Part[] {
  const parts: (Pick<Part, "key" | "page" | "about" | "sheet"> & { blocks: Block[] })[] = [];
  const sheets = new Map<string, (typeof parts)[number]>();
  for (const block of blocks) {
    const page = block.origin.page ?? block.origin.about_page;
    const about = block.origin.page === null && page !== null;
    const sheet = block.origin.sheet ?? null;
    // A sheet's name comes with the workbook, its comments after all cells.
    let part = sheet !== null ? sheets.get(sheet) : parts[parts.length - 1];
    if (part === undefined || part.page !== page || part.sheet !== sheet) {
      part = { key: `${parts.length}`, page, about, sheet, blocks: [] };
      parts.push(part);
      if (sheet !== null) sheets.set(sheet, part);
    }
    part.blocks.push(block);
  }
  const widths = columnsOfTables(blocks, longest);
  return parts
    .map(({ blocks: own, ...part }) => {
      const name = own.find((b) => b.origin.field?.endsWith("sheet name"));
      return {
        ...part,
        hidden: name?.origin.field === "hidden sheet name",
        named: name !== undefined && (found === null || found(name.id)),
        pieces: piecesOf(own, part.key, widths, found),
      };
    })
    .filter((part) => part.pieces.length > 0);
}

/** Which chunk draws a block; `null` for a row that is always drawn. */
export function chunkOfBlocks(parts: readonly Part[]): Map<string, string | null> {
  const result = new Map<string, string | null>();
  const add = (row: Row, key: string | null) =>
    row.cells.forEach((cell) => cell.blocks.forEach((b) => result.set(b.id, key)));
  for (const piece of parts.flatMap((p) => p.pieces)) {
    if (piece.kind === "text") {
      for (const chunk of piece.chunks) chunk.items.forEach((b) => result.set(b.id, chunk.key));
      continue;
    }
    if (piece.table.head !== null) add(piece.table.head, null);
    for (const chunk of piece.table.chunks) chunk.items.forEach((row) => add(row, chunk.key));
  }
  return result;
}

/** The blocks a part shows, in order. */
export function blocksOf(part: Part): Block[] {
  const ofRow = (row: Row) => row.cells.flatMap((cell) => cell.blocks);
  return part.pieces.flatMap((piece) =>
    piece.kind === "text"
      ? piece.chunks.flatMap((chunk) => chunk.items)
      : [...(piece.table.head ? ofRow(piece.table.head) : []), ...piece.table.chunks.flatMap((c) => c.items.flatMap(ofRow))],
  );
}

/** "A" for 1, "AB" for 28. */
export function lettersOf(column: number): string {
  let letters = "";
  for (let n = column; n > 0; n = Math.floor((n - 1) / 26)) {
    letters = String.fromCharCode(65 + ((n - 1) % 26)) + letters;
  }
  return letters;
}

/** The table a block is a cell of: a sheet, the whole CSV file or a table of a DOCX. */
function tableOf(block: Block): string | null {
  const { table, sheet, row, column, field } = block.origin;
  if (!row || !column) return null;
  if (table) return `table ${table}`;
  // Comments have the place of their cell too, but are not in it.
  return field && field !== "formula" ? null : `sheet ${sheet ?? ""}`;
}

interface Grid {
  columns: Column[];
  index: Map<number, number>; // column number -> its place among the columns
}

function columnsOfTables(blocks: readonly Block[], longest: (id: string) => number): Map<string, Grid> {
  const lengths = new Map<string, Map<number, number>>(); // table -> column -> characters
  for (const block of blocks) {
    const key = tableOf(block);
    if (key === null) continue;
    let columns = lengths.get(key);
    if (columns === undefined) lengths.set(key, (columns = new Map()));
    const column = block.origin.column!;
    const single = (block.origin.column_span ?? 1) === 1;
    const picture = (block.picture?.width ?? 0) / WIDE_LETTER;
    const length = single ? block.text.split("\n").reduce((n, line) => Math.max(n, line.length), Math.max(picture, longest(block.id))) : 0;
    columns.set(column, Math.max(columns.get(column) ?? 0, length));
    // A table of a text shows its empty columns too: it has a few.
    if (!key.startsWith("table ")) continue;
    const last = column + (block.origin.column_span ?? 1) - 1;
    for (let c = column + 1; c <= last; c++) if (!columns.has(c)) columns.set(c, 0);
    for (let c = column - 1; c >= 1 && !columns.has(c); c--) columns.set(c, 0);
  }
  const result = new Map<string, Grid>();
  for (const [key, columns] of lengths) {
    const sheet = key.startsWith("sheet ");
    const numbers = [...columns.keys()].sort((a, b) => a - b);
    result.set(key, {
      index: new Map(numbers.map((n, i) => [n, i])),
      columns: numbers.map((n) => {
        const width = Math.round(Math.min(Math.max(columns.get(n)!, 7), 32) * WIDE_LETTER + 18);
        return { letters: lettersOf(n), least: sheet ? width : Math.min(width, 64), share: width };
      }),
    });
  }
  return result;
}

function piecesOf(
  blocks: readonly Block[],
  key: string,
  grids: Map<string, Grid>,
  found: ((id: string) => boolean) | null,
): Piece[] {
  const runs: { table: string | null; blocks: Block[] }[] = [];
  const sheets = new Map<string, (typeof runs)[number]>();
  for (const block of blocks) {
    const table = tableOf(block);
    const sheet = table !== null && table.startsWith("sheet ") ? sheets.get(table) : undefined;
    const last = runs[runs.length - 1];
    if (sheet !== undefined) sheet.blocks.push(block);
    else if (last !== undefined && last.table === table) last.blocks.push(block);
    else {
      runs.push({ table, blocks: [block] });
      if (table?.startsWith("sheet ")) sheets.set(table, runs[runs.length - 1]);
    }
  }
  const pieces: Piece[] = [];
  runs.forEach((run, i) => {
    const name = `${key}.${i}`;
    if (run.table !== null) {
      const table = tableFrom(run.blocks, run.table, name, grids.get(run.table)!, found);
      if (table !== null) pieces.push({ kind: "table", table });
      return;
    }
    const shown = found === null ? run.blocks : run.blocks.filter((b) => found(b.id));
    const chunks = cut(shown, name, blockHeight, (b) => b.text.length, CHUNK_TEXT);
    if (chunks.length > 0) pieces.push({ kind: "text", chunks });
  });
  return pieces;
}

function tableFrom(
  blocks: readonly Block[],
  key: string,
  name: string,
  { columns, index }: Grid,
  found: ((id: string) => boolean) | null,
): Table | null {
  const sheet = key.startsWith("sheet ");
  const byRow = new Map<number, Map<number, Block[]>>();
  for (const block of blocks) {
    const { row, column } = block.origin;
    let cells = byRow.get(row!);
    if (cells === undefined) byRow.set(row!, (cells = new Map()));
    const cell = cells.get(column!);
    if (cell === undefined) cells.set(column!, [block]);
    else cell.push(block);
  }
  let numbers = [...byRow.keys()].sort((a, b) => a - b);
  const first = numbers[0];
  if (found !== null) {
    const has = (n: number) => [...byRow.get(n)!.values()].some((cell) => cell.some((b) => found(b.id)));
    const kept = numbers.filter(has);
    if (kept.length === 0) return null;
    // Without its first row the rest may say little.
    numbers = kept[0] === first ? kept : [first, ...kept];
  } else if (!sheet) {
    // Rows without text: a table of a text shows them, a sheet has its row numbers.
    numbers = Array.from({ length: numbers[numbers.length - 1] - first + 1 }, (_, i) => first + i);
  }
  const rows = numbers.map((number): Row => ({
    number,
    cells: [...(byRow.get(number) ?? [])]
      .sort(([a], [b]) => a - b)
      .map(([column, own]) => ({
        at: index.get(column)!,
        columns: columnsIn(index, column, own[0].origin.column_span ?? 1),
        rows: own[0].origin.row_span ?? 1,
        blocks: own,
      })),
  }));
  mergeDown(rows);
  const head =
    rows.length > LONG_TABLE &&
    rows[0].cells.length > 1 &&
    rows[0].cells.every(
      (c) => c.rows === 1 && c.blocks.reduce((n, b) => n + b.text.length, 0) <= HEAD_TEXT,
    )
      ? rows.shift()!
      : null;
  const total = columns.reduce((n, c) => n + c.share, 0);
  const height = (row: Row) => rowHeight(row, columns, total);
  const chunks = cut(rows, name, height, (row) => row.cells.length, CHUNK_CELLS, (row) =>
    Math.max(1, ...row.cells.map((c) => c.rows)),
  );
  return { key, columns, sheet, head, chunks };
}

/** How many of the shown columns a merged cell takes. */
function columnsIn(index: Map<number, number>, column: number, span: number): number {
  if (span === 1) return 1;
  let count = 0;
  // The span may be as wide as a sheet can be, the columns are those with text.
  if (span < index.size) for (let c = column; c < column + span; c++) count += Number(index.has(c));
  else for (const c of index.keys()) count += Number(c >= column && c < column + span);
  return Math.max(count, 1);
}

/** Merged cells over the rows that are shown, and never over a cell with text: the file
 * may hold text under them, and it is exported with the rest. */
function mergeDown(rows: Row[]): void {
  rows.forEach((row, i) => {
    row.cells.forEach((cell, k) => {
      const beside = row.cells[k + 1];
      if (beside !== undefined) cell.columns = Math.min(cell.columns, beside.at - cell.at);
      if (cell.rows === 1) return;
      const end = row.number + cell.rows;
      let count = 1;
      while (
        count < LONGEST &&
        i + count < rows.length &&
        rows[i + count].number < end &&
        !rows[i + count].cells.some((c) => c.at >= cell.at && c.at < cell.at + cell.columns)
      ) {
        count += 1;
      }
      cell.rows = count;
    });
  });
}

/** Chunks of about the same size; `reach`: how many items must stay together. */
function cut<T>(
  items: readonly T[],
  name: string,
  height: (item: T) => number,
  weight: (item: T) => number,
  most: number,
  reach: (item: T) => number = () => 1,
): Chunk<T>[] {
  const chunks: Chunk<T>[] = [];
  let [size, together] = [0, 0];
  items.forEach((item, i) => {
    const last = chunks[chunks.length - 1];
    if (last !== undefined && (i < together || (last.items.length < CHUNK_ITEMS && size + weight(item) <= most))) {
      last.items.push(item);
      last.height += height(item);
      size += weight(item);
    } else {
      chunks.push({ key: `${name}.${chunks.length}`, items: [item], height: height(item) });
      size = weight(item);
    }
    together = Math.max(together, i + reach(item));
  });
  return chunks;
}

const linesOf = (text: string, letters: number) =>
  text.split("\n").reduce((n, line) => n + Math.max(1, Math.ceil(line.length / letters)), 0);

const pictureHeight = ({ picture }: Block) =>
  picture === undefined ? 0 : picture.shown ? picture.width * picture.ratio + 12 : 2 * LINE;

function blockHeight(block: Block): number {
  if (block.picture !== undefined) return pictureHeight(block);
  return linesOf(block.text, (SIDE - 32) / LETTER) * LINE + 8 + (block.kind === "paragraph" ? 0 : 24);
}

function rowHeight(row: Row, columns: readonly Column[], total: number): number {
  const lines = row.cells.map((cell) => {
    const share = columns.slice(cell.at, cell.at + cell.columns).reduce((n, c) => n + c.share, 0);
    const least = columns.slice(cell.at, cell.at + cell.columns).reduce((n, c) => n + c.least, 0);
    const letters = Math.max(3, (Math.max((SIDE * share) / total, least) - 16) / LETTER);
    return cell.rows > 1 ? 1 : cell.blocks.reduce((n, b) => n + (b.picture ? pictureHeight(b) / LINE : linesOf(b.text, letters)), 0);
  });
  return Math.max(1, ...lines) * LINE + 9;
}
