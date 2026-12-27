import Box from "@mui/joy/Box";
import Button from "@mui/joy/Button";
import Checkbox from "@mui/joy/Checkbox";
import Input from "@mui/joy/Input";
import Sheet from "@mui/joy/Sheet";
import Stack from "@mui/joy/Stack";
import ToggleButtonGroup from "@mui/joy/ToggleButtonGroup";
import Typography from "@mui/joy/Typography";
import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { Block, DetectedEntity } from "../../api/types";
import {
  afterPieces,
  categoryFor,
  flowing,
  isHidden,
  MAX_VALUE,
  occurrences,
  primary,
  sections,
  segments,
  short,
  utf16Index,
  wholeWords,
  type ValueGroup,
} from "../../review/model";
import type { Mode } from "../../settings";
import { entityName, t } from "../../strings";
import { TypeSelect } from "./ValueList";

/** Past this many blocks, only those with detections are shown at first. */
const MANY_BLOCKS = 1500;
/** Below this width of the window two columns are too narrow to read. */
const WIDE = 1100;
/** The height of the headings that stay above the text. */
const HEADS = 52;

type View = "both" | "before" | "after";

/** The occurrence to show; chosen in the text, it is in view already. */
export interface Target {
  id: string;
  from: "list" | "text";
}

interface Props {
  documentId: string;
  blocks: Block[];
  /** Whether line ends inside paragraphs are the file's layout, not the text's (PDF). */
  flow: boolean;
  entities: DetectedEntity[]; // in reading order
  types: string[];
  group: ValueGroup | null; // the selected value
  target: Target | null;
  busy: boolean;
  mode: Mode;
  onMode: (mode: Mode) => void;
  onPick: (id: string) => void;
  onStep: (id: string) => void;
  onHideHere: (entity: DetectedEntity, hidden: boolean) => void;
  onAdd: (value: string, type: string) => void;
  onSeen: (pages: number, of: number) => void;
}

// Which pages were on screen, by document, while the window is open: numbers only.
const seenPages = new Map<string, Set<number>>();

interface Picked {
  value: string;
  problem: string | null; // why it cannot be hidden as selected
  left: number;
  top: number;
}

/** The document before and after, paragraph against paragraph. */
export function BeforeAfter(props: Props) {
  const { documentId, blocks, flow, entities, types, group, target, busy, mode } = props;
  const { onMode, onPick, onStep, onHideHere, onAdd, onSeen } = props;
  const scroller = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<View>(() => (window.innerWidth < WIDE ? "after" : "both"));
  const [picked, setPicked] = useState<Picked | null>(null);
  const usual = useRef(types.includes("PERSON") ? "PERSON" : types[0]); // for a short text
  const [type, setType] = useState(usual.current);

  const byBlock = useStableByBlock(entities);
  const many = blocks.length > MANY_BLOCKS;
  const [onlyFound, setOnlyFound] = useState(many);
  const shown = useMemo(
    () => (onlyFound ? blocks.filter((b) => byBlock.has(b.id)) : blocks),
    // With every block shown, a decision changes nothing here.
    [blocks, onlyFound, onlyFound ? byBlock : null],
  );
  const parts = useMemo(() => sections(shown), [shown]);
  const lastPage = useMemo(() => Math.max(0, ...parts.map((p) => p.page ?? 0)), [parts]);
  const totalPages = useMemo(
    () => new Set(blocks.map((b) => b.origin.page).filter((p) => p !== null)).size,
    [blocks],
  );

  const index = group?.entities.findIndex((e) => e.id === target?.id) ?? -1;
  const current = index >= 0 ? group!.entities[index] : null;
  const step = (by: number) => {
    const n = group!.entities.length;
    onStep(group!.entities[(index + by + n) % n].id);
  };

  // --- pages: which one is on screen, and which ones have been
  const [page, setPage] = useState(1);
  const [typed, setTyped] = useState<string | null>(null);
  const look = useCallback(() => {
    const box = scroller.current;
    if (box === null || lastPage === 0) return;
    const top = box.scrollTop + HEADS;
    const middle = box.scrollTop + box.clientHeight / 2;
    const bottom = box.scrollTop + box.clientHeight;
    const seen = seenPages.get(documentId) ?? new Set<number>();
    let now: number | null = null;
    for (const part of box.querySelectorAll<HTMLElement>("[data-page]")) {
      const [start, end] = [part.offsetTop, part.offsetTop + part.offsetHeight];
      if (start > bottom) break;
      if (end <= top) continue;
      const number = Number(part.dataset.page);
      now ??= number;
      // Seen: it fills the middle of the view, or all of the rest of it is in view.
      if (start <= middle ? end > middle || end <= bottom : end <= bottom) seen.add(number);
    }
    if (now !== null) setPage(now);
    seenPages.set(documentId, seen);
    onSeen(seen.size, totalPages);
  }, [documentId, lastPage, totalPages, onSeen]);
  useEffect(look, [look]);
  const timer = useRef<number | null>(null);
  const onScroll = () => {
    if (picked !== null) setPicked(null);
    // Not every page a quick scroll flies past: a look every now and then.
    timer.current ??= window.setTimeout(() => {
      timer.current = null;
      look();
    }, 250);
  };
  useEffect(() => () => window.clearTimeout(timer.current ?? undefined), []);

  const toPage = (wanted: number) => {
    const box = scroller.current;
    const all = [...(box?.querySelectorAll<HTMLElement>("[data-page]") ?? [])];
    const part = all.find((p) => Number(p.dataset.page) >= wanted) ?? all[all.length - 1];
    if (box !== null && part !== undefined) box.scrollTop = part.offsetTop - HEADS + 1;
  };

  // --- the chosen occurrence into view
  useEffect(() => {
    if (target === null) return;
    const frame = requestAnimationFrame(() => {
      const box = scroller.current;
      const found = [
        ...(box?.querySelectorAll<HTMLElement>(
          `[data-entity="${target.id}"], [data-after~="${target.id}"]`,
        ) ?? []),
      ].find((e) => e.offsetParent !== null);
      const place = found ?? box?.querySelector(`[data-has~="${target.id}"]`);
      place?.scrollIntoView({ block: target.from === "text" ? "nearest" : "center" });
    });
    return () => cancelAnimationFrame(frame);
  }, [target]);

  // --- text selected by hand: what the detection missed
  const texts = useMemo(() => new Map(blocks.map((b) => [b.id, b.text])), [blocks]);
  const takeSelection = () => {
    const selection = window.getSelection();
    const range = selection !== null && !selection.isCollapsed ? selection.getRangeAt(0) : null;
    const spans = range && scroller.current ? selected(range, scroller.current) : [];
    if (!range || spans.length === 0) return setPicked(null);
    const [{ block, start, end }] = spans;
    const text = texts.get(block) ?? "";
    const value = text.slice(...wholeWords(text, start, end)).split(/\s+/).join(" ");
    if (value === "") return setPicked(null);
    setType(categoryFor(value, usual.current));
    const rect = range.getBoundingClientRect();
    setPicked({
      value,
      problem:
        spans.length > 1 ? t.review.severalBlocks : value.length > MAX_VALUE ? t.review.tooLong : null,
      left: Math.max(8, Math.min(rect.left, window.innerWidth - 400)),
      top: rect.bottom + 120 < window.innerHeight ? rect.bottom + 8 : Math.max(8, rect.top - 110),
    });
  };

  const places = useMemo(
    () => (picked === null || picked.problem !== null ? 0 : occurrences(blocks, picked.value, type)),
    [blocks, picked, type],
  );

  useEffect(() => {
    if (picked === null) return;
    const close = (event: KeyboardEvent) => event.key === "Escape" && setPicked(null);
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [picked]);

  return (
    <Stack spacing={1} sx={{ minHeight: 0, minWidth: 0 }}>
      <Stack direction="row" alignItems="center" flexWrap="wrap" useFlexGap columnGap={1} rowGap={0.5}>
        <ToggleButtonGroup
          size="sm"
          value={view}
          onChange={(_, next) => next !== null && setView(next)}
          aria-label={t.review.view}
        >
          <Button value="both">{t.review.both}</Button>
          <Button value="before">{t.review.before}</Button>
          <Button value="after">{t.review.after}</Button>
        </ToggleButtonGroup>
        {group !== null && current !== null && (
          <Stack direction="row" alignItems="center" spacing={0.75} data-testid="occurrences">
            <Button size="sm" variant="outlined" color="neutral" aria-label={t.review.previous} onClick={() => step(-1)}>
              ←
            </Button>
            <Typography level="body-sm" sx={{ whiteSpace: "nowrap" }}>
              {t.review.of(index + 1, group.entities.length)}
            </Typography>
            <Button size="sm" variant="outlined" color="neutral" aria-label={t.review.next} onClick={() => step(1)}>
              →
            </Button>
            {group.entities.length > 1 && (
              <Button
                size="sm"
                variant="plain"
                disabled={busy}
                onClick={() => onHideHere(current, !isHidden(current))}
              >
                {isHidden(current) ? t.review.keepHere : t.review.hideHere}
              </Button>
            )}
          </Stack>
        )}
        <Box sx={{ flex: 1 }} />
        {many && (
          <Checkbox
            size="sm"
            label={t.review.onlyFound}
            title={t.review.bigDocument(blocks.length)}
            checked={onlyFound}
            onChange={(event) => setOnlyFound(event.target.checked)}
          />
        )}
        {lastPage > 1 && (
          <Stack direction="row" alignItems="center" spacing={0.75}>
            <Typography level="body-sm">{t.review.pageShort}</Typography>
            <Input
              size="sm"
              value={typed ?? String(page)}
              sx={{ width: 52 }}
              slotProps={{ input: { inputMode: "numeric", "aria-label": t.review.pageLabel } }}
              onChange={(event) => setTyped(event.target.value)}
              onKeyDown={(event) => event.key === "Enter" && (event.target as HTMLElement).blur()}
              onBlur={() => {
                const wanted = Number(typed);
                if (typed !== null && Number.isInteger(wanted) && wanted > 0) toPage(wanted);
                setTyped(null);
              }}
            />
            <Typography level="body-sm">{t.review.ofPages(lastPage)}</Typography>
          </Stack>
        )}
      </Stack>

      <Box sx={{ position: "relative", flex: 1, minHeight: 0 }}>
        <Sheet
          ref={scroller}
          variant="soft"
          data-testid="document-text"
          data-view={view}
          data-mode={mode}
          onMouseUp={takeSelection}
          onScroll={onScroll}
          sx={PAPER}
        >
          <div className="row heads">
            <div className="b">
              <Typography level="title-sm">{t.review.before}</Typography>
              <Typography level="body-xs">{t.review.beforeHint}</Typography>
            </div>
            <div className="a">
              <Typography level="title-sm">{t.review.after}</Typography>
              <Typography level="body-xs" sx={{ flex: 1 }} title={t.review.afterHint}>
                {t.review.preview}
              </Typography>
              <ToggleButtonGroup
                size="sm"
                value={mode}
                onChange={(_, next) => next !== null && onMode(next)}
                aria-label={t.review.replaceWith}
              >
                <Button value="placeholder">{t.review.placeholders}</Button>
                <Button value="blackout">{t.review.blackout}</Button>
              </ToggleButtonGroup>
            </div>
          </div>
          {parts.map((part) => (
            <section key={part.key} data-page={part.page ?? undefined}>
              <Caption text={part.page !== null ? t.review.page(part.page) : (part.sheet ?? "")} edge />
              {part.blocks.map((block) => (
                <BlockRow
                  key={block.id}
                  block={block}
                  flow={flow}
                  mode={mode}
                  entities={byBlock.get(block.id)}
                  selectedId={current?.block_id === block.id ? current.id : null}
                  onPick={onPick}
                />
              ))}
            </section>
          ))}
        </Sheet>
        {group !== null && <Places group={group} blocks={shown} onStep={onStep} />}
      </Box>

      {picked !== null && (
        <Sheet
          variant="outlined"
          data-testid="picked"
          sx={{ position: "fixed", left: picked.left, top: picked.top, zIndex: 1200, p: 1, borderRadius: "md", boxShadow: "lg", maxWidth: 390 }}
        >
          {picked.problem !== null ? (
            <Typography level="body-sm">{picked.problem}</Typography>
          ) : (
            <>
              <Typography level="body-xs" sx={{ mb: 0.5, overflowWrap: "anywhere" }}>
                <span data-testid="picked-value">{short(picked.value)}</span> ({t.review.places(places)})
              </Typography>
              <Stack direction="row" spacing={1}>
                <TypeSelect
                  types={types}
                  value={type}
                  onChange={(next) => {
                    setType(next);
                    // Remembered for the next short text, unless this one is a passage.
                    if (categoryFor(picked.value, "") === "") usual.current = next;
                  }}
                />
                <Button
                  size="sm"
                  disabled={busy}
                  onClick={() => {
                    onAdd(picked.value, type);
                    window.getSelection()?.removeAllRanges();
                    setPicked(null);
                  }}
                >
                  {t.review.hideEverywhere}
                </Button>
              </Stack>
            </>
          )}
        </Sheet>
      )}
    </Stack>
  );
}

interface Span {
  block: string;
  start: number;
  end: number;
}

/**
 * What a selection covers, by block, in the blocks' own text. Only the column it starts in
 * counts: the other one lies between two paragraphs, but was not meant. A triple click
 * ends the selection at the start of the next element, which covers nothing there.
 */
function selected(range: Range, box: HTMLElement): Span[] {
  const columnOf = (node: Node) =>
    (node instanceof Element ? node : node.parentElement)?.closest(".a, .b")?.classList;
  const column = (columnOf(range.startContainer) ?? columnOf(range.endContainer))?.contains("a") ? "a" : "b";
  const spans: Span[] = [];
  for (const piece of box.querySelectorAll<HTMLElement>(`.${column} [data-at]`)) {
    if (!range.intersectsNode(piece)) continue;
    const text = piece.textContent ?? "";
    const inside = (node: Node, offset: number) => (node instanceof Text ? offset : offset === 0 ? 0 : text.length);
    const from = piece.contains(range.startContainer) ? inside(range.startContainer, range.startOffset) : 0;
    const to = piece.contains(range.endContainer) ? inside(range.endContainer, range.endOffset) : text.length;
    if (from >= to) continue;
    const at = Number(piece.dataset.at);
    // A replaced value is taken whole: its placeholder is not the document's text.
    const whole = piece.dataset.to;
    const [start, end] = whole !== undefined ? [at, Number(whole)] : [at + from, at + to];
    const block = piece.closest<HTMLElement>("[data-block]")!.dataset.block!;
    const last = spans[spans.length - 1];
    if (last?.block === block) last.end = end;
    else if (text.slice(from, to).trim() !== "") spans.push({ block, start, end });
  }
  return spans;
}

/**
 * Detections by block. Each block keeps its list while its detections stay the same, so
 * that a decision redraws only the blocks it changed (a document may have thousands).
 */
function useStableByBlock(entities: DetectedEntity[]): Map<string, DetectedEntity[]> {
  const previous = useRef(new Map<string, DetectedEntity[]>());
  return useMemo(() => {
    const map = new Map<string, DetectedEntity[]>();
    for (const e of entities) {
      const list = map.get(e.block_id);
      if (list === undefined) map.set(e.block_id, [e]);
      else list.push(e);
    }
    for (const [id, list] of map) {
      const before = previous.current.get(id);
      // React Query keeps the objects of detections that did not change.
      if (before?.length === list.length && before.every((e, i) => e === list[i])) map.set(id, before);
    }
    previous.current = map;
    return map;
  }, [entities]);
}

function caption(block: Block): string {
  return [t.review.kinds[block.kind], block.origin.cell].filter(Boolean).join(" · ");
}

function Caption({ text, edge = false }: { text: string; edge?: boolean }) {
  return (
    <div className={edge ? "row edge" : "row"}>
      <div className="b note">{text}</div>
      <div className="a note">{text}</div>
    </div>
  );
}

interface BlockProps {
  block: Block;
  flow: boolean;
  mode: Mode;
  entities: DetectedEntity[] | undefined;
  selectedId: string | null;
  onPick: (id: string) => void;
}

const NONE: DetectedEntity[] = [];

const BlockRow = memo(function BlockRow({ block, flow, mode, entities = NONE, selectedId, onPick }: BlockProps) {
  // Same length as the block's text, so that offsets hold.
  const text = useMemo(() => (flow ? flowing(block.text) : block.text), [block.text, flow]);
  const before = useMemo(() => {
    let at = 0;
    return segments(text, entities).map((piece) => {
      const start = at;
      at += piece.text.length;
      return { ...piece, start };
    });
  }, [text, entities]);
  const after = useMemo(() => afterPieces(text, entities, mode), [text, entities, mode]);
  const spans = useMemo(() => {
    const at = utf16Index(text);
    return entities.map((e) => ({ id: e.id, start: at(e.start), end: at(e.end) }));
  }, [text, entities]);
  const label = caption(block);
  return (
    <>
      {label !== "" && <Caption text={label} />}
      <div className="row" data-block={block.id} data-has={entities.map((e) => e.id).join(" ") || undefined}>
        <div className="b text">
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
        </div>
        <div className="a text">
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
        </div>
      </div>
    </>
  );
});

/** Along the edge: where in the document the selected value stands. */
function Places({ group, blocks, onStep }: { group: ValueGroup; blocks: Block[]; onStep: (id: string) => void }) {
  const marks = useMemo(() => {
    const order = new Map(blocks.map((b, i) => [b.id, i]));
    const result = new Map<number, string>(); // one mark for each half percent
    for (const e of group.entities) {
      const at = Math.round((200 * (order.get(e.block_id) ?? 0)) / Math.max(blocks.length, 1)) / 2;
      if (!result.has(at)) result.set(at, e.id);
    }
    return [...result];
  }, [group, blocks]);
  return (
    <Box aria-hidden sx={{ position: "absolute", right: 2, top: 48, bottom: 8, width: 10 }} data-testid="places">
      {marks.map(([at, id]) => (
        <Box
          key={at}
          onClick={() => onStep(id)}
          sx={{ position: "absolute", top: `${at}%`, left: 0, right: 0, height: 4, borderRadius: 2, bgcolor: "primary.solidBg", cursor: "pointer" }}
        />
      ))}
    </Box>
  );
}

// One style sheet for the whole text: thousands of blocks are plain elements.
const PAPER = {
  position: "absolute",
  inset: 0,
  overflow: "auto",
  borderRadius: "md",
  pl: 1.5,
  pr: 2.5,
  pb: 2,
  "& .row": { display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", columnGap: "12px" },
  "&[data-view=before] .row, &[data-view=after] .row": {
    gridTemplateColumns: "minmax(0, 1fr)",
    maxWidth: 820,
    mx: "auto",
  },
  "&[data-view=before] .a, &[data-view=after] .b": { display: "none" },
  "& .heads": { position: "sticky", top: 0, zIndex: 2, py: 0.75, backgroundColor: "neutral.softBg" },
  "& .heads > div": { display: "flex", alignItems: "center", gap: 1, minHeight: 32, minWidth: 0, flexWrap: "wrap" },
  "& section": { mb: 1.5 },
  "& .text, & .note": { backgroundColor: "background.surface", px: 2 },
  "& .text": {
    py: 0.5,
    fontSize: "sm",
    lineHeight: 1.55,
    whiteSpace: "pre-wrap",
    hyphens: "auto",
    overflowWrap: "break-word",
    color: "text.primary",
  },
  "& .note": { pt: 0.75, fontSize: "xs", color: "text.tertiary", minHeight: 8 },
  "& .edge .note": { borderRadius: "6px 6px 0 0" },
  "& section > .row:last-child > div": { borderRadius: "0 0 6px 6px", pb: 1.5 },
  "& mark": { color: "inherit", borderRadius: "3px", cursor: "pointer", background: "none", px: "1px" },
  "& .b mark[data-hidden=true]": { backgroundColor: "warning.softActiveBg" },
  "& .b mark[data-hidden=false]": { borderBottom: "1px dotted", borderColor: "text.tertiary" },
  "& .a mark": { backgroundColor: "primary.softBg", color: "primary.softColor", fontWeight: 600, fontSize: "0.92em" },
  "&[data-mode=blackout] .a mark": { background: "none", color: "text.primary", fontSize: "1em" },
  "& mark.on": { boxShadow: "0 0 0 2px var(--joy-palette-primary-solidBg)" },
} as const;
