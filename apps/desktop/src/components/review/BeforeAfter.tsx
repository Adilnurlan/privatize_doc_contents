import Box from "@mui/joy/Box";
import Button from "@mui/joy/Button";
import Checkbox from "@mui/joy/Checkbox";
import Sheet from "@mui/joy/Sheet";
import Stack from "@mui/joy/Stack";
import ToggleButtonGroup from "@mui/joy/ToggleButtonGroup";
import Typography from "@mui/joy/Typography";
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useSettled } from "../../api/review";
import type { Block, DetectedEntity, Formatting } from "../../api/types";
import { chunkOfBlocks, layout, type Part } from "../../review/layout";
import { withPictures } from "../../review/look";
import {
  categoryFor,
  isCode,
  isHidden,
  MAX_VALUE,
  occurrences,
  replacementOf,
  short,
  wholeWords,
  type ValueGroup,
} from "../../review/model";
import { type Hit, hitsByBlock } from "../../review/search";
import type { Mode } from "../../settings";
import { t } from "../../strings";
import { BlockRow, Caption, type Drawing } from "./BlockRow";
import { Lazy } from "./Lazy";
import type { Now } from "./Search";
import { TABLE, TableRows } from "./TableRows";
import { settle } from "./settle";
import { Sketches } from "./Thumbnails";
import { currentOf, Occurrences, PageNumber, type Target, usePages, useSmallPages } from "./toolbar";
import { TypeSelect } from "./ValueList";

/** Past this many blocks, one may ask to see only those with detections. */
const MANY_BLOCKS = 1500;
/** Below this width of the window two columns are too narrow to read. */
const WIDE = 1100;
/** The height of the headings that stay above the text. */
const HEADS = 52;

type View = "both" | "before" | "after";

interface Props {
  documentId: string;
  blocks: Block[];
  formatting: Formatting;
  /** Whether line ends inside paragraphs are the file's layout, not the text's (PDF). */
  flow: boolean;
  entities: DetectedEntity[]; // in reading order
  types: string[];
  group: ValueGroup | null; // the selected value
  target: Target | null;
  hits: readonly Hit[]; // of the search
  now: Now | null; // the one to show
  busy: boolean;
  mode: Mode;
  onMode: (mode: Mode) => void;
  onPick: (id: string) => void;
  onStep: (id: string) => void;
  onHideHere: (entity: DetectedEntity, hidden: boolean) => void;
  onAdd: (value: string, type: string) => void;
  onSeen: (pages: number, of: number) => void;
  /** Goes first in the toolbar: the choice between the text and the pages. */
  children?: ReactNode;
}

interface Picked {
  value: string;
  problem: string | null; // why it cannot be hidden as selected
  left: number;
  top: number;
}

/** The document before and after: paragraph against paragraph, row against row. */
export function BeforeAfter(props: Props) {
  const { documentId, blocks, formatting, flow, entities, types, group, target, hits, now, busy, mode } = props;
  const { onMode, onPick, onStep, onHideHere, onAdd, onSeen, children } = props;
  const scroller = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<View>(() => (window.innerWidth < WIDE ? "after" : "both"));
  const [picked, setPicked] = useState<Picked | null>(null);
  const usual = useRef(types.includes("PERSON") ? "PERSON" : types[0]); // for a short text
  const [type, setType] = useState(usual.current);

  const byBlock = useStableByBlock(entities);
  const many = blocks.length > MANY_BLOCKS;
  const [onlyFound, setOnlyFound] = useState(false);
  const hitBlocks = useMemo(() => hitsByBlock(hits), [hits]);
  const parts = useMemo(
    () =>
      layout(withPictures(blocks, formatting), {
        found: onlyFound ? (id) => byBlock.has(id) || hitBlocks.has(id) : null,
        // Room for the replacements too. They hardly change, so no new layout for that.
        longest: (id) => Math.max(0, ...(byBlock.get(id) ?? []).map((e) => replacementOf(e).length)),
      }),
    // With every block shown, a decision changes nothing here.
    [blocks, formatting, onlyFound, onlyFound ? byBlock : null, onlyFound ? hitBlocks : null],
  );
  const chunkOf = useMemo(() => chunkOfBlocks(parts), [parts]);
  const lastPage = useMemo(() => Math.max(0, ...parts.map((p) => p.page ?? 0)), [parts]);
  const firstPage = useMemo(() => Math.min(lastPage, ...parts.flatMap((p) => p.page ?? [])), [parts, lastPage]);
  const pages = useMemo(
    () => [...new Set(blocks.map((b) => b.origin.page ?? b.origin.about_page).filter((p) => p !== null))],
    [blocks],
  );
  const about = useMemo(() => parts.filter((p) => p.about), [parts]);
  const { small, button: smallButton } = useSmallPages(about.length);
  const { page, seen, onScroll, toPage, turn } = usePages(scroller, documentId, pages, HEADS, onSeen);
  const current = currentOf(group, target);
  // Drawn wherever it is, so that it can be scrolled to.
  const wanted = [current?.block_id, now?.hit[0].block].map((id) => (id === undefined ? null : chunkOf.get(id)));
  const settled = useSettled(documentId);
  const changed = useMemo(() => {
    const result = new Map<string, string>();
    for (const { id, kind, origin } of blocks) {
      if (!(kind === "image_text" || isCode(kind)) || origin.part === null) continue;
      const hidden = (byBlock.get(id) ?? []).filter(isHidden).map((e) => `${e.id} ${replacementOf(e)}`);
      if (hidden.length > 0) result.set(origin.part, [result.get(origin.part), ...hidden].join("|"));
    }
    return result;
  }, [blocks, byBlock]);
  const drawing = useMemo<Drawing>(
    () => ({
      documentId, formats: formatting.blocks ?? {}, changed, settled, flow, mode, byBlock, selected: current,
      hits: hitBlocks, now: now?.index ?? null, onPick,
    }),
    [documentId, formatting, changed, settled, flow, mode, byBlock, current, hitBlocks, now, onPick],
  );

  // --- the chosen occurrence into view
  useEffect(() => {
    const box = scroller.current;
    if (target === null || box === null) return;
    const show = () => {
      const found = [
        ...box.querySelectorAll<HTMLElement>(`[data-entity="${target.id}"], [data-after~="${target.id}"]`),
      ].find((e) => e.offsetParent !== null);
      const place = found ?? box.querySelector(`[data-has~="${target.id}"]`);
      place?.scrollIntoView({ block: target.from === "text" ? "nearest" : "center" });
    };
    let stop = () => {};
    const frame = requestAnimationFrame(() => {
      if (target.from === "text") show();
      else stop = settle(box, show);
    });
    return () => {
      cancelAnimationFrame(frame);
      stop();
    };
  }, [target]);

  // --- the place of the search into view
  useEffect(() => {
    const box = scroller.current;
    if (now === null || box === null) return;
    const [{ block, start }] = now.hit;
    const show = () => {
      const shown = (elements: Iterable<HTMLElement>) => [...elements].find((e) => e.offsetParent !== null);
      const rows = [...box.querySelectorAll<HTMLElement>(`[data-block="${CSS.escape(block)}"]`)];
      // In the text after, a replacement may stand there instead.
      const place =
        shown(box.querySelectorAll<HTMLElement>(".hit.now")) ??
        shown(rows.flatMap((row) => [...row.querySelectorAll<HTMLElement>("[data-to]")]).filter(
          (e) => Number(e.dataset.at) <= start && start < Number(e.dataset.to),
        )) ??
        shown(rows);
      place?.scrollIntoView({ block: "center" });
    };
    let stop = () => {};
    const frame = requestAnimationFrame(() => (stop = settle(box, show)));
    return () => {
      cancelAnimationFrame(frame);
      stop();
    };
  }, [now]);

  // --- the pieces of a wide table, before and after, scroll sideways together
  const sideways = useRef(new Map<string, number>());
  const follow = useCallback((from: HTMLElement) => {
    const { wide } = from.dataset;
    if (wide === undefined || Math.abs((sideways.current.get(wide) ?? 0) - from.scrollLeft) <= 1) return;
    sideways.current.set(wide, from.scrollLeft);
    for (const other of scroller.current!.querySelectorAll<HTMLElement>("[data-wide]")) {
      if (other !== from && other.dataset.wide === wide) other.scrollLeft = from.scrollLeft;
    }
  }, []);
  const place = useCallback((element: HTMLElement) => {
    element.scrollLeft = sideways.current.get(element.dataset.wide ?? "") ?? 0;
  }, []);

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
        {children}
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
        {smallButton}
        <Occurrences group={group} target={target} busy={busy} onStep={onStep} onHideHere={onHideHere} />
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
        <PageNumber about={about.length > 0} page={page} first={firstPage} last={lastPage} onPage={toPage} onTurn={turn} />
      </Stack>

      <Stack direction="row" spacing={1} sx={{ flex: 1, minHeight: 0 }}>
        {small && <Sketches parts={about} byBlock={byBlock} page={page} seen={seen} onPage={toPage} />}
        <Box sx={{ position: "relative", flex: 1, minWidth: 0 }}>
          <Sheet
            ref={scroller}
            variant="soft"
            data-testid="document-text"
            data-view={view}
            data-mode={mode}
            onMouseUp={takeSelection}
            onScrollCapture={(event) => follow(event.target as HTMLElement)}
            onScroll={() => {
              if (picked !== null) setPicked(null);
              onScroll();
            }}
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
            {parts.map((part, n) => (
              <section key={part.key} data-page={part.page ?? undefined}>
                <Caption text={titleOf(part)} edge />
                {part.pieces.map((piece, i) => {
                  const drawn = (key: string) => wanted.includes(key) || (n === 0 && i === 0 && key.endsWith(".0"));
                  return piece.kind === "text" ? (
                    piece.chunks.map((chunk) => (
                      <Lazy key={chunk.key} scroller={scroller} height={chunk.height} drawn={drawn(chunk.key)}>
                        {() => chunk.items.map((block) => <BlockRow key={block.id} block={block} drawing={drawing} />)}
                      </Lazy>
                    ))
                  ) : (
                    <TableRows
                      key={i}
                      table={piece.table}
                      drawing={drawing}
                      scroller={scroller}
                      drawn={drawn}
                      place={place}
                    />
                  );
                })}
              </section>
            ))}
          </Sheet>
          {group !== null && <Places group={group} blocks={blocks} onStep={onStep} />}
        </Box>
      </Stack>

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
    // Bold words are elements of their own inside a piece.
    const inside = (node: Node, offset: number) => {
      const until = document.createRange();
      until.setStart(piece, 0);
      until.setEnd(node, offset);
      return until.toString().length;
    };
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

function titleOf(part: Part): string {
  if (part.page !== null) return part.about ? t.review.aboutPage(part.page) : t.review.page(part.page);
  if (part.sheet === null) return "";
  const what = part.hidden ? t.review.hiddenSheet : t.review.sheet;
  return part.named ? what : `${what} «${part.sheet}»`;
}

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
  "& .heads": { position: "sticky", top: 0, zIndex: 3, py: 0.75, backgroundColor: "neutral.softBg" },
  "& .heads > div": { display: "flex", alignItems: "center", gap: 1, minHeight: 32, minWidth: 0, flexWrap: "wrap" },
  "& section": { mb: 1.5 },
  // Chunks drawn above the view would move it: Lazy keeps it where it was.
  overflowAnchor: "none",
  scrollPaddingTop: HEADS,
  "& .text, & .note, & .paper": { backgroundColor: "background.surface", px: "var(--edge)", "--edge": "16px" },
  "& .text": {
    py: 0.5,
    fontSize: "sm",
    lineHeight: 1.55,
    whiteSpace: "pre-wrap",
    hyphens: "auto",
    overflowWrap: "break-word",
    color: "text.primary",
  },
  "& .text[data-heading]": { fontWeight: 700 },
  "& .text[data-heading='1']": { fontSize: "lg", lineHeight: 1.4, pt: 1 },
  "& .text[data-heading='2']": { fontSize: "md", pt: 0.75 },
  // Made up by Word, not in the text: it cannot be selected.
  "& .text[data-label]::before": { content: 'attr(data-label) "\\00a0"', color: "text.secondary" },
  "& .bold": { fontWeight: 700 },
  "& .italic": { fontStyle: "italic" },
  "& .underline": { textDecoration: "underline" },
  "& .strike": { textDecoration: "line-through" },
  "& .underline.strike": { textDecoration: "underline line-through" },
  "& .paper": { py: 0.75, overflow: "hidden" },
  "& .picture": {
    maxWidth: "100%",
    display: "inline-block",
    verticalAlign: "top",
    fontSize: "xs",
    color: "text.tertiary",
  },
  "& .picture.none": { p: 1, border: "1px dashed", borderColor: "neutral.outlinedBorder", borderRadius: "sm" },
  "& .picture img": { display: "block", width: "100%", height: "100%" },
  "& .note": { pt: 0.75, fontSize: "xs", color: "text.tertiary", minHeight: 8 },
  "& .edge .note": { borderRadius: "6px 6px 0 0" },
  "& section::after": { content: '""', display: "block", height: 6 },
  ...TABLE,
  "& mark": { color: "inherit", borderRadius: "3px", cursor: "pointer", background: "none", px: "1px" },
  "& .b mark[data-hidden=true]": { backgroundColor: "warning.softActiveBg" },
  "& .b mark[data-hidden=false]": { borderBottom: "1px dotted", borderColor: "text.tertiary" },
  "& .a mark": { backgroundColor: "primary.softBg", color: "primary.softColor", fontWeight: 600, fontSize: "0.92em" },
  "&[data-mode=blackout] .a mark": { background: "none", color: "text.primary", fontSize: "1em" },
  "& mark.on": { boxShadow: "0 0 0 2px var(--joy-palette-primary-solidBg)" },
  "& .hit": { backgroundColor: "primary.softActiveBg", borderRadius: "2px" },
  // Over a value the colour goes on saying that it will be hidden.
  "& mark[data-hidden=true] .hit": {
    background: "none",
    boxShadow: "inset 0 -3px 0 var(--joy-palette-primary-solidBg)",
  },
  "& .hit.now": { outline: "2px solid", outlineColor: "var(--joy-palette-primary-solidBg)", outlineOffset: "1px" },
} as const;
