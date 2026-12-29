import Box from "@mui/joy/Box";
import Button from "@mui/joy/Button";
import Sheet from "@mui/joy/Sheet";
import Stack from "@mui/joy/Stack";
import ToggleButtonGroup from "@mui/joy/ToggleButtonGroup";
import Typography from "@mui/joy/Typography";
import {
  memo,
  type KeyboardEvent,
  type PointerEvent,
  type ReactNode,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { errorBody } from "../../api/client";
import { type After, usePagePicture, useSettled } from "../../api/review";
import type { DetectedEntity, Layout, PageArea, PageSize, Place } from "../../api/types";
import {
  between,
  bigEnough,
  type Box as Shares,
  CORNERS,
  type Corner,
  type Mark,
  marksByPage,
  moved,
  onPage,
  pictureWidth,
  type Point,
  pointOn,
  replaced,
  resized,
} from "../../review/areas";
import { isHidden, type ValueGroup } from "../../review/model";
import type { Hit, HitState } from "../../review/search";
import type { Mode } from "../../settings";
import { entityName, errorText, t } from "../../strings";
import { place } from "./place";
import type { Now } from "./Search";
import { Thumbnails } from "./Thumbnails";
import { currentOf, Occurrences, PageNumber, type Target, usePages, useSmallPages } from "./toolbar";
import { useNear } from "./useNear";

/** The height of the headings that stay above the pages. */
const HEADS = 48;
/** Below this width of the window two pages side by side are too small to read. */
const WIDE = 1320;
const GAP = 14; // pixels between the page before and after
const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 2.5];
/** A pointer that moved less than this (in pixels) clicked. */
const CLICK = 4;
const NO_MARKS: Mark[] = [];
const NO_HITS: HitMark[] = [];

/** A line of a place of the search on a page. */
interface HitMark {
  index: number;
  state: HitState;
  place: Place;
}

/** The area chosen, and the page it is shown chosen on (one may be on every page). */
export interface AreaTarget {
  id: string;
  page: number | null; // null: the page on screen
  from: "list" | "page";
}

type View = "both" | "before" | "after";
type Side = "before" | "after";

// States of the review, numbered for the pictures of the pages after.
let revisions = 0;

interface Props {
  documentId: string;
  layout: Layout;
  entities: DetectedEntity[]; // in reading order
  group: ValueGroup | null; // the selected value
  target: Target | null;
  busy: boolean;
  areas: PageArea[];
  area: AreaTarget | null;
  /** The places of the search: what becomes of each, where it is (once known), and the
   * one to show. */
  hits: readonly Hit[];
  states: readonly HitState[];
  places: readonly Place[][] | null;
  now: Now | null;
  mode: Mode;
  onMode: (mode: Mode) => void;
  onArea: (area: AreaTarget | null) => void;
  onPaint: (areas: PageArea[], message: string) => void;
  onRemoveArea: (area: PageArea) => void;
  onPick: (id: string) => void;
  onStep: (id: string) => void;
  onHideHere: (entity: DetectedEntity, hidden: boolean) => void;
  onSeen: (pages: number, of: number) => void;
  children?: ReactNode;
}

/** The document's real pages, before and after: what was found is highlighted, and areas
 * are painted over. */
export function PageView(props: Props) {
  const { documentId, layout, entities, group, target, busy, areas, area, onArea, onPaint, onRemoveArea } = props;
  const { hits, states, places, now, mode, onMode, onPick, onStep, onHideHere, onSeen, children } = props;
  const scroller = useRef<HTMLDivElement>(null);
  const [painting, setPainting] = useState(true);
  const [zoom, setZoom] = useState(1);
  const [view, setView] = useState<View>(() => (window.innerWidth < WIDE ? "before" : "both"));


  // A new picture of the pages after for each state of the review, once the engine has it.
  const revision = useMemo(() => ++revisions, [entities, areas]);
  const settled = useSettled(documentId);
  const after = useMemo<After>(() => ({ mode, revision }), [mode, revision]);

  const numbers = useMemo(() => layout.pages.map((_, i) => i + 1), [layout.pages]);
  const { page, seen, look, onScroll, toPage, turn } = usePages(scroller, documentId, numbers, HEADS, onSeen, 0.4);
  const marks = useMemo(() => marksByPage(entities, layout.places), [entities, layout.places]);
  const current = currentOf(group, target);
  const hitMarks = useMemo(() => {
    const result = new Map<number, HitMark[]>();
    places?.forEach((lines, index) => {
      for (const at of lines) {
        const list = result.get(at.page) ?? [];
        result.set(at.page, list);
        list.push({ index, state: states[index], place: at });
      }
    });
    return result;
  }, [places, states]);
  const nowhere =
    (current !== null && (layout.places[current.id] ?? []).length === 0) ||
    (now !== null && places !== null && places[now.index]?.length === 0);

  // --- how wide a page is on screen: its picture is asked for that sharp
  const [room, setRoom] = useState(0);
  useEffect(() => {
    const box = scroller.current;
    if (box === null) return;
    const observer = new ResizeObserver(() => setRoom(box.clientWidth));
    observer.observe(box);
    return () => observer.disconnect();
  }, []);
  const free = view === "both" ? (room - 40 - GAP) / 2 : room - 40;
  const width = Math.round(Math.max(200, Math.min(free, 860)) * zoom);

  // The same place stays on screen when the pages change size.
  const before = useRef({ width: 0, page: 1 });
  useEffect(() => {
    const last = before.current;
    if (last.width !== 0 && last.width !== width) toPage(last.page);
    before.current = { width, page: last.page };
    look(); // the pages have their places only now
  }, [width, toPage, look]);
  useEffect(() => {
    before.current.page = page;
  }, [page]);

  // --- what was chosen into view
  useEffect(() => {
    if (target === null) return;
    const frame = requestAnimationFrame(() => {
      scroller.current
        ?.querySelector(`[data-entity="${target.id}"]`)
        ?.scrollIntoView({ block: target.from === "text" ? "nearest" : "center" });
    });
    return () => cancelAnimationFrame(frame);
  }, [target]);
  // The place of the search, once it is known where that is.
  const known = places !== null && places.length === hits.length;
  useEffect(() => {
    if (now === null || !known) return;
    const frame = requestAnimationFrame(() => {
      scroller.current?.querySelector(".found.now")?.scrollIntoView({ block: "center" });
    });
    return () => cancelAnimationFrame(frame);
  }, [now, known]);
  const chosen = areas.find((a) => a.id === area?.id) ?? null;
  useEffect(() => {
    if (area?.from !== "list" || chosen === null) return;
    const on = chosen.page ?? page;
    onArea({ id: chosen.id, page: on, from: "page" });
    toPage(on, Math.max(0, chosen.y - 0.2));
  }, [area, chosen, page, onArea, toPage]);

  // --- the handlers the pages get stay the same, so that only a changed page is redrawn
  const latest = useRef({ areas, onPaint, onArea, onPick, onRemoveArea });
  latest.current = { areas, onPaint, onArea, onPick, onRemoveArea };
  const pages = layout.pages.length;
  const { small, button: smallButton } = useSmallPages(pages);
  const handlers = useMemo<SheetHandlers>(
    () => ({
      select: (id, on) => latest.current.onArea(id === null ? null : { id, page: on, from: "page" }),
      pick: (id) => latest.current.onPick(id),
      add: (box, on) => {
        const next: PageArea = { id: crypto.randomUUID(), page: on, ...box };
        latest.current.onPaint([...latest.current.areas, next], t.review.painted(on));
        latest.current.onArea({ id: next.id, page: on, from: "page" });
      },
      change: (next, message) => latest.current.onPaint(replaced(latest.current.areas, next), message),
      spread: (chosen, on) =>
        latest.current.onPaint(
          replaced(latest.current.areas, { ...chosen, page: chosen.page === null ? on : null }),
          chosen.page === null ? t.review.paintedHere(on) : t.review.paintedEverywhere(pages),
        ),
      remove: (removed) => latest.current.onRemoveArea(removed),
    }),
    [pages],
  );
  const byPage = useAreasByPage(areas, pages);

  const step = (by: number) => setZoom((z) => ZOOMS[ZOOMS.indexOf(z) + by] ?? z);
  return (
    <Stack spacing={1} sx={{ minHeight: 0, minWidth: 0 }}>
      <Stack direction="row" alignItems="center" flexWrap="wrap" useFlexGap columnGap={1} rowGap={0.5}>
        {children}
        <Button
          size="sm"
          variant={painting ? "solid" : "outlined"}
          color={painting ? "primary" : "neutral"}
          aria-pressed={painting}
          title={t.review.paintHint}
          onClick={() => setPainting(!painting)}
        >
          {t.review.paint}
        </Button>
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
        <Box sx={{ flex: 1 }} />
        <Stack direction="row" alignItems="center" spacing={0.5}>
          <Button size="sm" variant="outlined" color="neutral" aria-label={t.review.zoomOut} disabled={zoom === ZOOMS[0]} onClick={() => step(-1)}>
            −
          </Button>
          <Typography level="body-sm" sx={{ minWidth: 42, textAlign: "center" }} data-testid="zoom">
            {Math.round(zoom * 100)}%
          </Typography>
          <Button size="sm" variant="outlined" color="neutral" aria-label={t.review.zoomIn} disabled={zoom === ZOOMS[ZOOMS.length - 1]} onClick={() => step(1)}>
            +
          </Button>
        </Stack>
      </Stack>
      <Stack direction="row" alignItems="center" flexWrap="wrap" useFlexGap columnGap={1} rowGap={0.5}>
        {smallButton}
        <Occurrences group={group} target={target} busy={busy} onStep={onStep} onHideHere={onHideHere} />
        <Typography level="body-xs" color={nowhere ? "warning" : "neutral"} sx={{ flex: 1 }}>
          {nowhere ? t.review.notOnPage : painting && group === null && t.review.paintHint}
        </Typography>
        <PageNumber page={page} last={pages} onPage={toPage} onTurn={turn} />
      </Stack>
      <Stack direction="row" spacing={1} sx={{ flex: 1, minHeight: 0 }}>
        {small && (
          <Thumbnails
            documentId={documentId}
            sizes={layout.pages}
            marks={marks}
            areas={byPage}
            page={page}
            seen={seen}
            onPage={toPage}
          />
        )}
        <Sheet
          ref={scroller}
          variant="soft"
          data-testid="document-pages"
          data-painting={painting || undefined}
          onScroll={onScroll}
          data-view={view}
          sx={PAPER}
        >
          <div className="heads" style={{ minWidth: view === "both" ? 2 * width + GAP : width }}>
            {view !== "after" && (
              <div style={{ width }}>
                <Typography level="title-sm">{t.review.before}</Typography>
                <Typography level="body-xs">{t.review.beforeHint}</Typography>
              </div>
            )}
            {view !== "before" && (
              <div style={{ width }}>
                <Typography level="title-sm">{t.review.after}</Typography>
                <Typography level="body-xs" noWrap sx={{ flex: 1 }} title={t.review.afterPageHint}>
                  {t.review.afterPage}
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
            )}
          </div>
          {room > 0 &&
            layout.pages.map((size, i) => (
              <PageRow
                key={i}
                documentId={documentId}
                number={i + 1}
                pages={pages}
                size={size}
                width={width}
                marks={marks.get(i + 1) ?? NO_MARKS}
                hits={hitMarks.get(i + 1) ?? NO_HITS}
                now={hitMarks.get(i + 1)?.some((h) => h.index === now?.index) ? now!.index : null}
                currentId={current?.id ?? null}
                areas={byPage[i]}
                selected={chosen !== null && area?.page === i + 1 ? chosen.id : null}
                painting={painting}
                view={view}
                after={after}
                settled={settled}
                on={handlers}
              />
            ))}
        </Sheet>
      </Stack>
    </Stack>
  );
}

/** Areas by page; a page keeps its list while its areas stay the same. */
function useAreasByPage(areas: PageArea[], pages: number): PageArea[][] {
  const previous = useRef<PageArea[][]>([]);
  return useMemo(() => {
    const lists = Array.from({ length: pages }, (_, i) => {
      const list = areas.filter((a) => onPage(a, i + 1));
      const last = previous.current[i];
      return last?.length === list.length && last.every((a, n) => a === list[n]) ? last : list;
    });
    previous.current = lists;
    return lists;
  }, [areas, pages]);
}

interface SheetHandlers {
  select: (id: string | null, page: number) => void;
  pick: (entityId: string) => void;
  add: (box: Shares, page: number) => void;
  change: (area: PageArea, message: string) => void;
  spread: (area: PageArea, page: number) => void;
  remove: (area: PageArea) => void;
}

interface RowProps extends Omit<SheetProps, "side" | "acting" | "near"> {
  view: View;
}

/** One page: as it is, as it will be, or both side by side. */
const PageRow = memo(function PageRow({ view, ...sheet }: RowProps) {
  const row = useRef<HTMLElement>(null);
  const near = useNear(row, "[data-testid=document-pages]", "700px 0px");
  return (
    <section ref={row} data-page={sheet.number}>
      <Typography level="body-xs" sx={{ mb: 0.5 }}>{t.review.page(sheet.number)}</Typography>
      <div className="row">
        {view !== "after" && <PageSheet {...sheet} side="before" acting near={near} />}
        {view !== "before" && <PageSheet {...sheet} side="after" acting={view === "after"} near={near} />}
      </div>
    </section>
  );
});

interface SheetProps {
  side: Side;
  /** The chosen area has its corners and its menu here. */
  acting: boolean;
  near: boolean; // on screen, or almost
  after: After;
  settled: boolean;
  documentId: string;
  number: number;
  pages: number;
  size: PageSize;
  width: number;
  marks: Mark[];
  hits: HitMark[];
  now: number | null;
  currentId: string | null;
  areas: PageArea[];
  selected: string | null;
  painting: boolean;
  on: SheetHandlers;
}

/** One gesture: from the pointer going down to it going up. */
interface Gesture {
  from: Point;
  x: number;
  y: number;
  area: PageArea | null; // moved or resized; null: a new one is drawn
  corner: Corner | null;
  mark: string | null; // a click on it chooses the value
  dragged: boolean;
}

function PageSheet(props: SheetProps) {
  const { side, acting, near, after, settled } = props;
  const { documentId, number, pages, size, width, marks, hits, now, currentId, areas, selected, painting, on } = props;
  const sheet = useRef<HTMLDivElement>(null);
  const done = side === "after";
  const picture = usePagePicture(
    documentId,
    number,
    pictureWidth(width, window.devicePixelRatio),
    done ? after : null,
    near && (!done || settled),
  );

  const gesture = useRef<Gesture | null>(null);
  // What the gesture would leave: a new box, or the area as moved so far.
  const [draft, setDraft] = useState<{ id: string | null; box: Shares } | null>(null);

  const down = (event: PointerEvent<HTMLDivElement>) => {
    const hit = event.target as HTMLElement;
    if (event.button !== 0 || hit.closest("[data-menu], button") !== null) return;
    const id = hit.closest<HTMLElement>("[data-area]")?.dataset.area;
    const area = areas.find((a) => a.id === id) ?? null;
    const box = sheet.current!.getBoundingClientRect();
    gesture.current = {
      from: pointOn(box, event.clientX, event.clientY),
      x: event.clientX,
      y: event.clientY,
      area,
      corner: (hit.dataset.corner as Corner | undefined) ?? null,
      mark: hit.closest<HTMLElement>("[data-entity]")?.dataset.entity ?? null,
      dragged: false,
    };
    if (area !== null || painting) sheet.current!.setPointerCapture(event.pointerId);
  };

  const result = (g: Gesture, event: PointerEvent): Shares => {
    const to = pointOn(sheet.current!.getBoundingClientRect(), event.clientX, event.clientY);
    if (g.area === null) return between(g.from, to);
    return g.corner === null
      ? moved(g.area, to.x - g.from.x, to.y - g.from.y)
      : resized(g.area, g.corner, to);
  };

  const move = (event: PointerEvent<HTMLDivElement>) => {
    const g = gesture.current;
    if (g === null || (g.area === null && !painting)) return;
    if (!g.dragged && Math.hypot(event.clientX - g.x, event.clientY - g.y) < CLICK) return;
    g.dragged = true;
    setDraft({ id: g.area?.id ?? null, box: result(g, event) });
  };

  const up = (event: PointerEvent<HTMLDivElement>) => {
    const g = gesture.current;
    gesture.current = null;
    setDraft(null);
    if (g === null) return;
    if (g.area !== null) {
      on.select(g.area.id, number);
      if (g.dragged) {
        const { x, y, width, height } = result(g, event);
        on.change(
          { ...g.area, x, y, width, height },
          g.corner === null ? t.review.areaMoved : t.review.areaResized,
        );
      }
      return;
    }
    if (g.dragged) {
      const box = result(g, event);
      if (bigEnough(box)) return on.add(box, number);
    } else if (g.mark !== null) {
      return on.pick(g.mark);
    }
    on.select(null, number);
  };

  const cancel = () => {
    gesture.current = null;
    setDraft(null);
  };

  return (
    <div
      ref={sheet}
      className={`sheet ${side}`}
      data-testid={done ? `page-after-${number}` : `page-${number}`}
      data-fresh={(picture.data !== undefined && !picture.isPlaceholderData) || undefined}
      style={{ width, aspectRatio: `${size.width} / ${size.height}` }}
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={up}
      onPointerCancel={cancel}
    >
      {picture.data !== undefined ? (
        <img src={picture.data} alt={t.review.pageAlt(number)} draggable={false} />
      ) : (
        <div className="wait">
          {picture.error ? (
            <>
              {errorText(errorBody(picture.error).code, errorBody(picture.error).message)}
              <Button size="sm" variant="outlined" onClick={() => void picture.refetch()}>
                {t.review.pageAgain}
              </Button>
            </>
          ) : (
            t.review.pageLoading
          )}
        </div>
      )}
      {marks.map(({ entity, place: at }, i) => (
        <span
          key={`${entity.id}-${i}`}
          className={entity.id === currentId ? "mark on" : "mark"}
          style={place(at)}
          data-entity={entity.id}
          data-hidden={isHidden(entity)}
          title={`${entityName(entity.entity_type)}: ${t.review.state[isHidden(entity) ? "all" : "none"]}`}
        />
      ))}
      {hits.map(({ index, state, place: at }, i) => (
        <span
          key={`hit ${i}`}
          className={index === now ? "found now" : "found"}
          style={place(at)}
          data-state={state}
        />
      ))}
      {areas.map((area) => (
        <Area
          key={area.id}
          area={area}
          box={draft?.id === area.id ? draft.box : area}
          selected={area.id === selected}
          acting={acting}
          page={number}
          pages={pages}
          menu={draft === null}
          on={on}
        />
      ))}
      {draft !== null && draft.id === null && <div className="draft" style={place(draft.box)} />}
      {done && picture.isPlaceholderData && <div className="note">{t.review.pageUpdating}</div>}
    </div>
  );
}

interface AreaProps {
  area: PageArea;
  box: Shares;
  selected: boolean;
  acting: boolean;
  page: number;
  pages: number;
  menu: boolean;
  on: SheetHandlers;
}

const ARROWS: Record<string, [number, number]> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
};

/** A painted area; the chosen one has corners to drag, a menu, and answers to keys. */
function Area({ area, box, selected, acting, page, pages, menu, on }: AreaProps) {
  const element = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (selected && acting) element.current?.focus({ preventScroll: true });
  }, [selected, acting]);

  const keys = (event: KeyboardEvent) => {
    if (event.target !== element.current) return; // a button of the menu
    const arrow = ARROWS[event.key];
    if (arrow !== undefined) {
      const by = event.shiftKey ? 0.02 : 0.003;
      on.change(moved(area, arrow[0] * by, arrow[1] * by), t.review.areaMoved);
    } else if (event.key === "Delete" || event.key === "Backspace") {
      on.remove(area);
    } else if (event.key === "Escape") {
      on.select(null, page);
      element.current?.blur(); // the arrows turn pages again
    } else if (event.key === "Enter" || event.key === " ") {
      on.select(area.id, page);
    } else {
      return;
    }
    event.preventDefault();
  };

  // Below the area, or above it near the end of the page.
  const below = box.y + box.height < 0.92;
  return (
    <div
      ref={element}
      className={selected ? "area on" : "area"}
      style={place(box)}
      data-area={area.id}
      role="button"
      tabIndex={0}
      aria-label={t.review.areas}
      aria-pressed={selected}
      onKeyDown={keys}
    >
      {selected && acting && CORNERS.map((corner) => <i key={corner} data-corner={corner} className={corner} />)}
      {selected && acting && menu && (
        <div
          className="menu"
          data-menu
          data-testid="area-menu"
          style={{
            ...(below ? { top: "calc(100% + 10px)" } : { bottom: "calc(100% + 10px)" }),
            ...(box.x < 0.5 ? { left: 0 } : { right: 0 }),
          }}
        >
          {pages > 1 && (
            <Button size="sm" variant="plain" onClick={() => on.spread(area, page)}>
              {area.page === null ? t.review.thisPage : t.review.everyPage}
            </Button>
          )}
          <Button size="sm" variant="plain" color="danger" onClick={() => on.remove(area)}>
            {t.review.removeArea}
          </Button>
        </div>
      )}
    </div>
  );
}

const CORNER = 22; // pixels to catch with a pointer; the square drawn is smaller

const PAPER = {
  position: "relative",
  flex: 1,
  minHeight: 0,
  overflow: "auto",
  borderRadius: "md",
  px: 2,
  pb: 6,
  "& .heads": {
    position: "sticky",
    top: 0,
    zIndex: 5,
    display: "flex",
    gap: `${GAP}px`,
    width: "max-content",
    mx: "auto",
    py: 0.75,
    backgroundColor: "neutral.softBg",
    // The shadows of the pages below end beside the headings, not under them.
    boxShadow: "-6px 0 var(--joy-palette-neutral-softBg), 6px 0 var(--joy-palette-neutral-softBg)",
  },
  "& .heads > div": { display: "flex", alignItems: "center", gap: 1, height: 34, minWidth: 0 },
  "& section": { pb: 1, width: "max-content", mx: "auto" },
  "& .row": { display: "flex", gap: `${GAP}px` },
  "& .sheet": {
    position: "relative",
    backgroundColor: "#fff", // paper, in the dark theme too
    boxShadow: "sm",
    userSelect: "none",
    WebkitUserSelect: "none",
  },
  "&[data-painting] .sheet": { cursor: "crosshair", touchAction: "none" },
  "& img": { position: "absolute", inset: 0, width: "100%", height: "100%", display: "block" },
  "& .wait": {
    position: "absolute",
    inset: 0,
    display: "flex",
    flexDirection: "column",
    gap: 1,
    alignItems: "center",
    justifyContent: "center",
    p: 4,
    textAlign: "center",
    fontSize: "sm",
    color: "#555e68",
  },
  "& .mark": { position: "absolute", cursor: "pointer", borderRadius: "2px", mixBlendMode: "multiply" },
  "& .mark[data-hidden=true]": { backgroundColor: "#ffc56b" },
  "& .mark[data-hidden=false]": { borderBottom: "1.5px dotted #555e68" },
  "& .mark.on": { mixBlendMode: "normal", backgroundColor: "transparent", boxShadow: "0 0 0 2px var(--joy-palette-primary-solidBg)" },
  "& .mark.on[data-hidden=true]": { backgroundColor: "#ffc56b66" },
  "& .found": { position: "absolute", pointerEvents: "none", borderRadius: "2px", mixBlendMode: "multiply", backgroundColor: "#b9d8f8" },
  // Over a value the colour goes on saying that it will be hidden.
  "& .found[data-state=hidden]": { backgroundColor: "transparent", boxShadow: "inset 0 -2px 0 #0b6bcb" },
  "& .found.now": { outline: "2px solid #0b6bcb", outlineOffset: "2px" },
  // There is nothing of it there.
  "& .after .found[data-state=hidden]": { boxShadow: "none", outline: "none" },
  "& .area": {
    position: "absolute",
    // Dark, but what is under it still shows: the export makes it solid.
    backgroundColor: "rgb(17 17 17 / 0.72)",
    border: "1.5px solid #111",
    cursor: "move",
    touchAction: "none",
  },
  // What the file will have there.
  "& .after .area": { backgroundColor: "#000", borderColor: "#000" },
  "& .after .mark, & .after .mark.on": { backgroundColor: "transparent", borderBottom: "none" },
  "& .note": {
    position: "absolute",
    top: 6,
    right: 6,
    px: 1,
    borderRadius: "sm",
    fontSize: "xs",
    backgroundColor: "background.popup",
    color: "text.secondary",
    boxShadow: "sm",
    pointerEvents: "none",
  },
  "& .area:focus": { outline: "none" },
  "& .area.on, & .area:focus-visible": {
    boxShadow: "0 0 0 2px var(--joy-palette-primary-solidBg)",
    borderColor: "#fff",
    zIndex: 2,
  },
  "& .area i": { position: "absolute", width: CORNER, height: CORNER, m: `${-CORNER / 2}px`, touchAction: "none" },
  "& .area i::after": {
    content: '""',
    position: "absolute",
    inset: "5px",
    backgroundColor: "#fff",
    border: "2px solid var(--joy-palette-primary-solidBg)",
    borderRadius: "3px",
  },
  "& .area .nw": { left: 0, top: 0, cursor: "nwse-resize" },
  "& .area .ne": { left: "100%", top: 0, cursor: "nesw-resize" },
  "& .area .sw": { left: 0, top: "100%", cursor: "nesw-resize" },
  "& .area .se": { left: "100%", top: "100%", cursor: "nwse-resize" },
  "& .menu": {
    position: "absolute",
    display: "flex",
    whiteSpace: "nowrap",
    cursor: "default",
    p: 0.5,
    borderRadius: "md",
    border: "1px solid",
    borderColor: "divider",
    backgroundColor: "background.popup",
    boxShadow: "md",
    zIndex: 3,
  },
  "& .draft": {
    position: "absolute",
    border: "1.5px dashed var(--joy-palette-primary-solidBg)",
    backgroundColor: "rgb(11 107 203 / 0.18)",
    pointerEvents: "none",
  },
} as const;
