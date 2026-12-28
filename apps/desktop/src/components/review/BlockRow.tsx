// The text of a block, before and after.
import { type CSSProperties, memo, useMemo } from "react";

import type { Block, BlockFormat, DetectedEntity } from "../../api/types";
import { type ShownBlock, styled } from "../../review/look";
import { afterPieces, flowing, isHidden, primary, segments, utf16Index } from "../../review/model";
import type { Mode } from "../../settings";
import { entityName, t } from "../../strings";
import { TextPicture } from "./TextPicture";

/** What a block is, when it is not plain text. */
export function caption(block: Block): string {
  if (block.origin.field?.endsWith("sheet name")) return ""; // the heading above says it
  return [t.review.kinds[block.kind], block.origin.cell].filter(Boolean).join(" · ");
}

export function Caption({ text, edge = false }: { text: string; edge?: boolean }) {
  return (
    <div className={edge ? "row edge" : "row"}>
      <div className="b note">{text}</div>
      <div className="a note">{text}</div>
    </div>
  );
}

/** How every block of a document is drawn. */
export interface Drawing {
  documentId: string;
  formats: Readonly<Record<string, BlockFormat>>;
  /** Of image parts with something hidden in them: a name of what is. */
  changed: ReadonlyMap<string, string>;
  settled: boolean; // the engine has every change of the review
  flow: boolean;
  mode: Mode;
  byBlock: ReadonlyMap<string, DetectedEntity[]>;
  selected: DetectedEntity | null;
  onPick: (id: string) => void;
}

/** What drawing this block needs of it: a decision redraws only the blocks it changed. */
export function blockProps(block: Block, { flow, formats, mode, byBlock, selected, onPick }: Drawing): TextProps {
  return {
    text: block.text,
    whole: block.kind === "code" || block.kind === "unread_code",
    spans: formats[block.id]?.spans,
    flow,
    mode,
    entities: byBlock.get(block.id) ?? NONE,
    selectedId: selected?.block_id === block.id ? selected.id : null,
    onPick,
  };
}

interface TextProps {
  text: string;
  whole: boolean; // a QR code: hidden whole or not at all
  spans: BlockFormat["spans"];
  flow: boolean;
  mode: Mode;
  entities: DetectedEntity[];
  selectedId: string | null;
  onPick: (id: string) => void;
}

const NONE: DetectedEntity[] = [];

/** `start` to `end` of the block's text, bold and the like as in the file. */
function Words({ text, start, end, spans }: { text: string; start: number; end: number; spans: BlockFormat["spans"] }) {
  if (spans === undefined) return text.slice(start, end);
  return styled(text, start, end, spans).map((piece, i) =>
    piece.style === "" ? piece.text : <span key={i} className={piece.style}>{piece.text}</span>,
  );
}

/** What of its look belongs to the whole block; `room` pixels are there for an indent. */
export function lookOf(format: BlockFormat | undefined, room: number) {
  if (format === undefined) return {};
  const style: CSSProperties = {};
  // Not set to both edges: a column is too narrow for that.
  if (format.align === "center" || format.align === "right") style.textAlign = format.align;
  if (format.indent) style.paddingInlineStart = `calc(var(--edge) + ${Math.min(format.indent * 0.7, room)}px)`;
  return { style, "data-heading": format.heading && Math.min(format.heading, 3), "data-label": format.label };
}

/** Same length as the block's text, so that offsets hold. */
const useShown = (text: string, flow: boolean) => useMemo(() => (flow ? flowing(text) : text), [text, flow]);

export const Before = memo(function Before({ text: own, spans, flow, entities, selectedId, onPick }: TextProps) {
  const text = useShown(own, flow);
  const before = useMemo(() => {
    let at = 0;
    return segments(text, entities).map((piece) => {
      const start = at;
      at += piece.text.length;
      return { ...piece, start };
    });
  }, [text, entities]);
  return (
    <>
      {before.map((piece) => {
        const shown = primary(piece.entities);
        if (shown === undefined) {
          const end = piece.start + piece.text.length;
          return (
            <span key={piece.start} data-at={piece.start}>
              <Words text={text} start={piece.start} end={end} spans={spans} />
            </span>
          );
        }
        const on = piece.entities.some((e) => e.id === selectedId);
        const anchor = on ? selectedId! : shown.id;
        const hidden = piece.entities.some(isHidden);
        return (
          <mark
            key={piece.start}
            data-at={piece.start}
            data-entity={anchor}
            data-status={shown.status}
            data-hidden={hidden}
            className={on ? "on" : undefined}
            title={`${entityName(shown.entity_type)}: ${t.review.state[hidden ? "all" : "none"]}`}
            onClick={() => onPick(anchor)}
          >
            <Words text={text} start={piece.start} end={piece.start + piece.text.length} spans={spans} />
          </mark>
        );
      })}
    </>
  );
});

export const After = memo(function After({ text: own, whole, spans, flow, mode, entities, selectedId, onPick }: TextProps) {
  const text = useShown(own, flow);
  const after = useMemo(() => afterPieces(text, entities, mode, whole), [text, entities, mode, whole]);
  const places = useMemo(() => {
    const at = utf16Index(text);
    return entities.map((e) => ({ id: e.id, start: at(e.start), end: at(e.end) }));
  }, [text, entities]);
  return (
    <>
      {after.map((piece) => {
        if (piece.entity === null) {
          return (
            <span key={piece.start} data-at={piece.start}>
              <Words text={text} start={piece.start} end={piece.end} spans={spans} />
            </span>
          );
        }
        const inside = places.filter((s) => s.start < piece.end && s.end > piece.start).map((s) => s.id);
        const on = selectedId !== null && inside.includes(selectedId);
        return (
          <mark
            key={piece.start}
            data-at={piece.start}
            data-to={piece.end}
            data-after={inside.join(" ")}
            className={on ? "on" : undefined}
            title={entityName(piece.entity.entity_type)}
            onClick={() => onPick(piece.entity!.id)}
          >
            {piece.text}
          </mark>
        );
      })}
    </>
  );
});

/** The detections of a block, for finding the one to scroll to. */
export const idsOf = (entities: DetectedEntity[]) => entities.map((e) => e.id).join(" ") || undefined;

export function BlockRow({ block, drawing }: { block: ShownBlock; drawing: Drawing }) {
  if (block.picture !== undefined) {
    return (
      <div className="row">
        {(["b", "a"] as const).map((side) => (
          <div key={side} className={`${side} paper`} style={{ textAlign: block.picture!.align === "justify" ? undefined : block.picture!.align }}>
            <TextPicture picture={block.picture!} side={side} drawing={drawing} />
          </div>
        ))}
      </div>
    );
  }
  const props = blockProps(block, drawing);
  const label = caption(block);
  const look = lookOf(drawing.formats[block.id], 60);
  return (
    <>
      {label !== "" && <Caption text={label} />}
      <div className="row" data-block={block.id} data-has={idsOf(props.entities)}>
        <div className="b text" {...look}>
          <Before {...props} />
        </div>
        <div className="a text" {...look}>
          <After {...props} />
        </div>
      </div>
    </>
  );
}
