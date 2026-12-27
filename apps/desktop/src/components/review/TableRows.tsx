// A table of the document, before and after: row against row, so that both stay level.
import { type CSSProperties, type RefObject, useLayoutEffect, useRef } from "react";

import type { Row, Table } from "../../review/layout";
import { After, Before, blockProps, caption, type Drawing, idsOf, lookOf } from "./BlockRow";
import { Lazy } from "./Lazy";
import { TextPicture } from "./TextPicture";

const NUMBER = 44; // pixels: the row numbers of a sheet

interface Props {
  table: Table;
  drawing: Drawing;
  scroller: RefObject<HTMLElement | null>;
  drawn: (chunk: string) => boolean;
  /** Scrolls a new piece of the table sideways to where the others are. */
  place: (element: HTMLElement) => void;
}

export function TableRows({ table, drawing, scroller, drawn, place }: Props) {
  const { columns, sheet, head, chunks } = table;
  const template = [
    ...(sheet ? [`${NUMBER}px`] : []),
    ...columns.map((c) => `minmax(${c.least}px, ${c.share}fr)`),
  ].join(" ");
  const least = columns.reduce((n, c) => n + c.least, sheet ? NUMBER : 0);
  const common = { table, template, drawing, place };
  return (
    <div className="table" data-testid="table">
      {(sheet || head !== null) && (
        <Rows {...common} className="top" letters={sheet} rows={head === null ? [] : [head]} />
      )}
      {chunks.map((chunk) => (
        <Lazy key={chunk.key} scroller={scroller} height={chunk.height} drawn={drawn(chunk.key)}>
          {() => <Rows {...common} rows={chunk.items} />}
        </Lazy>
      ))}
      <div className="row rail" aria-hidden>
        {(["b", "a"] as const).map((side) => (
          <div key={side} className={side} data-wide={table.key}>
            <div style={{ width: least, height: 1 }} />
          </div>
        ))}
      </div>
    </div>
  );
}

interface RowsProps {
  table: Table;
  template: string;
  rows: Row[];
  letters?: boolean; // the letters of the columns above them
  className?: string;
  drawing: Drawing;
  place: (element: HTMLElement) => void;
}

function Rows({ table, template, rows, letters = false, className = "", drawing, place }: RowsProps) {
  const element = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    for (const side of element.current!.children) place(side as HTMLElement);
  }, [place]);
  const first = table.sheet ? 2 : 1; // the first column of cells
  const above = letters ? 1 : 0;
  const count = rows.length + above;
  const side = (name: "b" | "a") => (
    <div
      className={`${name} cells`}
      data-wide={table.key}
      style={{ gridRow: `1 / span ${count}`, gridTemplateColumns: template }}
    >
      {/* The lines of the grid; a cell with text covers those inside it. */}
      {Array.from({ length: count }, (_, i) => (
        <i key={`r${i}`} className="line" style={{ gridRow: i + 1 }} />
      ))}
      {table.columns.map((_, i) => (
        <i key={`c${i}`} className="post" style={{ gridColumn: i + first, gridRow: `1 / span ${count}` }} />
      ))}
      {letters && <span className="ruler corner" style={{ gridArea: "1 / 1" }} />}
      {letters &&
        table.columns.map((column, i) => (
          <span key={`l${i}`} className="ruler" style={{ gridArea: `1 / ${i + first}` }}>
            {column.letters}
          </span>
        ))}
      {rows.map((row, i) => (
        <RowCells
          key={row.number}
          row={row}
          at={i + 1 + above}
          left={rows.length - i}
          first={first}
          side={name}
          drawing={drawing}
        />
      ))}
    </div>
  );
  return (
    <div ref={element} className={`row ${className}`} style={{ gridTemplateRows: `repeat(${count}, auto)` }}>
      {side("b")}
      {side("a")}
    </div>
  );
}

interface RowCellsProps {
  row: Row;
  at: number; // its line in the grid
  left: number; // rows from here to the end of this piece
  first: number;
  side: "b" | "a";
  drawing: Drawing;
}

function RowCells({ row, at, left, first, side, drawing }: RowCellsProps) {
  const Text = side === "b" ? Before : After;
  return (
    <>
      {first === 2 && (
        <span className="ruler number" style={{ gridArea: `${at} / 1` }}>
          {row.number}
        </span>
      )}
      {row.cells.map((cell) => {
        const area: CSSProperties = {
          gridColumn: `${cell.at + first} / span ${cell.columns}`,
          gridRow: `${at} / span ${Math.min(cell.rows, left)}`,
        };
        const shaded = cell.blocks.some((block) => drawing.formats[block.id]?.shaded);
        return (
          <div key={cell.at} className={shaded ? "cell shaded" : "cell"} style={area}>
            {cell.blocks.map((block) => {
              if (block.picture !== undefined) {
                return <TextPicture key={block.id} picture={block.picture} side={side} drawing={drawing} />;
              }
              const props = blockProps(block, drawing);
              return (
                <div key={block.id} data-block={block.id} data-has={idsOf(props.entities)}>
                  {block.kind !== "table_cell" && <small>{caption(block)}</small>}
                  <div className={`${side} text`} {...lookOf(drawing.formats[block.id], 24)}>
                    <Text {...props} />
                  </div>
                </div>
              );
            })}
          </div>
        );
      })}
    </>
  );
}

const LINE = "1px solid";

export const TABLE = {
  "& .table": { position: "relative" },
  "& .table .top": { position: "sticky", top: 44, zIndex: 2 },
  "& .cells": {
    display: "grid",
    // Rows as high as the higher of the two sides.
    gridTemplateRows: "subgrid",
    overflowX: "auto",
    overflowY: "hidden",
    scrollbarWidth: "none",
    "&::-webkit-scrollbar": { display: "none" },
    borderLeft: LINE,
    borderColor: "neutral.outlinedBorder",
    backgroundColor: "background.surface",
  },
  "& .table > :first-of-type .cells": { borderTop: LINE, borderColor: "neutral.outlinedBorder" },
  "& .top .cell .text": { fontWeight: 600 },
  "& .line": { gridColumn: "1 / -1", borderBottom: LINE, borderColor: "neutral.outlinedBorder" },
  "& .post": { borderRight: LINE, borderColor: "neutral.outlinedBorder" },
  "& .cell": {
    minWidth: 0,
    px: 1,
    py: 0.5,
    borderRight: LINE,
    borderBottom: LINE,
    borderColor: "neutral.outlinedBorder",
    backgroundColor: "background.surface",
  },
  "& .cell.shaded, & .cell.shaded .text": { backgroundColor: "background.level2" },
  "& .cell .text": { p: 0, "--edge": "0px", overflowWrap: "anywhere" },
  "& .cell small": { fontSize: "xs", color: "text.tertiary" },
  "& .ruler": {
    fontSize: "xs",
    textAlign: "center",
    color: "text.tertiary",
    backgroundColor: "background.level1",
    borderRight: LINE,
    borderBottom: LINE,
    borderColor: "neutral.outlinedBorder",
    py: 0.25,
    userSelect: "none",
    WebkitUserSelect: "none",
  },
  "& .ruler.number, & .ruler.corner": { position: "sticky", left: 0, zIndex: 1, py: 0.6 },
  // The one scroll bar of a table wider than its column.
  "& .rail": { position: "sticky", bottom: 0, zIndex: 1 },
  "& .rail > div": { overflowX: "auto", overflowY: "hidden" },
} as const;
