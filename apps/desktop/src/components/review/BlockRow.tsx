// The text of a block, before and after.
import { memo, useMemo } from "react";

import type { Block, DetectedEntity } from "../../api/types";
import { afterPieces, flowing, isHidden, primary, segments, utf16Index } from "../../review/model";
import type { Mode } from "../../settings";
import { entityName, t } from "../../strings";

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
  flow: boolean;
  mode: Mode;
  byBlock: ReadonlyMap<string, DetectedEntity[]>;
  selected: DetectedEntity | null;
  onPick: (id: string) => void;
}

/** What drawing this block needs of it: a decision redraws only the blocks it changed. */
export function blockProps(block: Block, { flow, mode, byBlock, selected, onPick }: Drawing): TextProps {
  return {
    text: block.text,
    flow,
    mode,
    entities: byBlock.get(block.id) ?? NONE,
    selectedId: selected?.block_id === block.id ? selected.id : null,
    onPick,
  };
}

interface TextProps {
  text: string;
  flow: boolean;
  mode: Mode;
  entities: DetectedEntity[];
  selectedId: string | null;
  onPick: (id: string) => void;
}

const NONE: DetectedEntity[] = [];

/** Same length as the block's text, so that offsets hold. */
const useShown = (text: string, flow: boolean) => useMemo(() => (flow ? flowing(text) : text), [text, flow]);

export const Before = memo(function Before({ text: own, flow, entities, selectedId, onPick }: TextProps) {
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
          return <span key={piece.start} data-at={piece.start}>{piece.text}</span>;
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
            {piece.text}
          </mark>
        );
      })}
    </>
  );
});

export const After = memo(function After({ text: own, flow, mode, entities, selectedId, onPick }: TextProps) {
  const text = useShown(own, flow);
  const after = useMemo(() => afterPieces(text, entities, mode), [text, entities, mode]);
  const spans = useMemo(() => {
    const at = utf16Index(text);
    return entities.map((e) => ({ id: e.id, start: at(e.start), end: at(e.end) }));
  }, [text, entities]);
  return (
    <>
      {after.map((piece) => {
        if (piece.entity === null) {
          return <span key={piece.start} data-at={piece.start}>{piece.text}</span>;
        }
        const inside = spans.filter((s) => s.start < piece.end && s.end > piece.start).map((s) => s.id);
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

export function BlockRow({ block, drawing }: { block: Block; drawing: Drawing }) {
  const props = blockProps(block, drawing);
  const label = caption(block);
  return (
    <>
      {label !== "" && <Caption text={label} />}
      <div className="row" data-block={block.id} data-has={idsOf(props.entities)}>
        <div className="b text">
          <Before {...props} />
        </div>
        <div className="a text">
          <After {...props} />
        </div>
      </div>
    </>
  );
}
