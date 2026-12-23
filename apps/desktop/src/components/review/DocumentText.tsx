import Box from "@mui/joy/Box";
import Checkbox from "@mui/joy/Checkbox";
import Sheet from "@mui/joy/Sheet";
import Stack from "@mui/joy/Stack";
import Typography from "@mui/joy/Typography";
import { memo, useMemo, useRef, useState } from "react";

import type { Block, DetectedEntity } from "../../api/types";
import { originParts, primary, segments } from "../../review/model";
import { entityName, t } from "../../strings";

/** Past this many blocks, only those with detections are shown at first. */
const MANY_BLOCKS = 1500;

interface Props {
  blocks: Block[];
  entities: DetectedEntity[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onTextSelected: (text: string) => void;
}

/** The document's text with its detections marked; a click on one selects it. */
export function DocumentText({ blocks, entities, selectedId, onSelect, onTextSelected }: Props) {
  // Each block keeps its list while its detections stay the same, so that a decision
  // redraws only the blocks it changed (a document may have thousands).
  const previous = useRef(new Map<string, DetectedEntity[]>());
  const byBlock = useMemo(() => {
    const map = new Map<string, DetectedEntity[]>();
    for (const e of entities) {
      const list = map.get(e.block_id);
      if (list === undefined) map.set(e.block_id, [e]);
      else list.push(e);
    }
    for (const [id, list] of map) {
      const before = previous.current.get(id);
      if (before !== undefined && sameMarks(before, list)) map.set(id, before);
    }
    previous.current = map;
    return map;
  }, [entities]);
  const many = blocks.length > MANY_BLOCKS;
  const [onlyFound, setOnlyFound] = useState(many);
  const shown = onlyFound ? blocks.filter((b) => byBlock.has(b.id)) : blocks;
  const selectedBlock = entities.find((e) => e.id === selectedId)?.block_id ?? null;

  const takeSelection = () => {
    const text = window.getSelection()?.toString().trim() ?? "";
    if (text !== "" && text.length <= 500) onTextSelected(text);
  };

  return (
    <Stack spacing={1} sx={{ minHeight: 0, flex: 1 }}>
      <Stack direction="row" alignItems="center" spacing={2}>
        <Typography level="title-md" sx={{ flex: 1 }}>{t.review.preview}</Typography>
        <Checkbox
          size="sm"
          label={t.review.onlyFound}
          checked={onlyFound}
          onChange={(event) => setOnlyFound(event.target.checked)}
        />
      </Stack>
      {many && onlyFound && (
        <Typography level="body-xs">{t.review.bigDocument(blocks.length)}</Typography>
      )}
      <Sheet
        variant="outlined"
        data-testid="document-text"
        onMouseUp={takeSelection}
        sx={{ p: 2, borderRadius: "md", overflow: "auto", flex: 1, minHeight: 0 }}
      >
        {shown.map((block) => (
          <BlockText
            key={block.id}
            block={block}
            entities={byBlock.get(block.id)}
            selectedId={selectedBlock === block.id ? selectedId : null}
            onSelect={onSelect}
          />
        ))}
      </Sheet>
    </Stack>
  );
}

/** Whether two lists of a block's detections draw the same. */
function sameMarks(a: DetectedEntity[], b: DetectedEntity[]): boolean {
  return (
    a.length === b.length &&
    a.every((x, i) => {
      const y = b[i];
      return (
        x.id === y.id &&
        x.status === y.status &&
        x.suggestion === y.suggestion &&
        x.entity_type === y.entity_type &&
        x.start === y.start &&
        x.end === y.end
      );
    })
  );
}

function caption(block: Block): string | null {
  const where = originParts(block.origin);
  const parts = [
    t.review.kinds[block.kind],
    where.page !== undefined ? t.review.page(where.page) : undefined,
    where.sheet !== undefined || where.cell !== undefined
      ? [where.sheet, where.cell].filter(Boolean).join("!")
      : undefined,
  ].filter(Boolean);
  return parts.length > 0 ? parts.join(" · ") : null;
}

interface BlockProps {
  block: Block;
  entities: DetectedEntity[] | undefined;
  selectedId: string | null;
  onSelect: (id: string) => void;
}

const BlockText = memo(function BlockText({ block, entities, selectedId, onSelect }: BlockProps) {
  const pieces = useMemo(() => segments(block.text, entities ?? []), [block.text, entities]);
  const label = caption(block);
  return (
    <Box sx={{ mb: 1 }}>
      {label !== null && (
        <Typography level="body-xs" sx={{ color: "text.tertiary" }}>{label}</Typography>
      )}
      <Typography level="body-md" component="div" sx={{ whiteSpace: "pre-wrap" }}>
        {pieces.map((piece, i) => {
          const shown = primary(piece.entities);
          if (shown === undefined) return <span key={i}>{piece.text}</span>;
          const selected = piece.entities.some((e) => e.id === selectedId);
          return (
            <Mark
              key={i}
              entity={shown}
              selected={selected}
              // The first piece of an entity carries its id, for scrolling to it.
              anchor={piece.entities.find((e) => e.id === selectedId) ?? shown}
              onSelect={onSelect}
            >
              {piece.text}
            </Mark>
          );
        })}
      </Typography>
    </Box>
  );
});

function Mark({
  entity,
  selected,
  anchor,
  onSelect,
  children,
}: {
  entity: DetectedEntity;
  selected: boolean;
  anchor: DetectedEntity;
  onSelect: (id: string) => void;
  children: string;
}) {
  const color =
    entity.status === "approved"
      ? "success"
      : entity.status === "rejected"
        ? "neutral"
        : entity.suggestion
          ? "primary"
          : "warning";
  return (
    <Box
      component="mark"
      data-entity={anchor.id}
      data-status={entity.status}
      title={`${entityName(entity.entity_type)} · ${t.review.status[entity.status]}`}
      onClick={() => onSelect(anchor.id)}
      sx={{
        cursor: "pointer",
        color: "inherit",
        borderRadius: "2px",
        backgroundColor: entity.status === "rejected" ? "transparent" : `${color}.softBg`,
        textDecoration: entity.status === "rejected" ? "underline dotted" : "none",
        outline: entity.suggestion && entity.status === "pending" ? "1px dashed" : "none",
        outlineColor: `${color}.outlinedBorder`,
        boxShadow: selected ? "0 0 0 2px var(--joy-palette-primary-solidBg)" : "none",
      }}
    >
      {children}
    </Box>
  );
}
