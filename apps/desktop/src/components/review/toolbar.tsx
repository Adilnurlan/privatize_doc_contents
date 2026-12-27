// What the two views of the review (the text, the pages) share: walking through the
// places of a value, the page number, and which pages were on screen.
import Button from "@mui/joy/Button";
import Input from "@mui/joy/Input";
import Stack from "@mui/joy/Stack";
import Typography from "@mui/joy/Typography";
import { useCallback, useEffect, useRef, useState, type ReactNode, type RefObject } from "react";

import type { DetectedEntity } from "../../api/types";
import { isHidden, type ValueGroup } from "../../review/model";
import { t } from "../../strings";
import { settle } from "./settle";

/** The occurrence to show; chosen in the document, it is in view already. */
export interface Target {
  id: string;
  from: "list" | "text";
}

interface OccurrencesProps {
  group: ValueGroup | null; // the selected value
  target: Target | null;
  busy: boolean;
  onStep: (id: string) => void;
  onHideHere: (entity: DetectedEntity, hidden: boolean) => void;
}

/** The occurrence of the selected value that is being looked at. */
export function currentOf(group: ValueGroup | null, target: Target | null): DetectedEntity | null {
  return group?.entities.find((e) => e.id === target?.id) ?? null;
}

export function Occurrences({ group, target, busy, onStep, onHideHere }: OccurrencesProps) {
  const current = currentOf(group, target);
  if (group === null || current === null) return null;
  const index = group.entities.indexOf(current);
  const step = (by: number) => {
    const n = group.entities.length;
    onStep(group.entities[(index + by + n) % n].id);
  };
  return (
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
        <Button size="sm" variant="plain" disabled={busy} onClick={() => onHideHere(current, !isHidden(current))}>
          {isHidden(current) ? t.review.keepHere : t.review.hideHere}
        </Button>
      )}
    </Stack>
  );
}

/** Fewer pages than this need no overview. */
const MANY = 4;
// Whether the small pages are shown; kept while the window is open.
let lastSmall = true;

/** The button that shows every page small, and whether they are shown. */
export function useSmallPages(pages: number): { small: boolean; button: ReactNode } {
  const [small, setSmall] = useState(lastSmall);
  if (pages < MANY) return { small: false, button: null };
  const button = (
    <Button
      size="sm"
      variant={small ? "soft" : "outlined"}
      color="neutral"
      aria-pressed={small}
      onClick={() => {
        lastSmall = !small;
        setSmall(!small);
      }}
    >
      {t.review.thumbnails}
    </Button>
  );
  return { small, button };
}

interface PageNumberProps {
  about?: boolean; // the pages are only about right
  page: number;
  first?: number;
  last: number;
  onPage: (page: number) => void;
  onTurn: (by: 1 | -1) => void;
}

export function PageNumber({ about = false, page, first = 1, last, onPage, onTurn }: PageNumberProps) {
  const [typed, setTyped] = useState<string | null>(null);
  if (last <= 1) return null;
  return (
    <Stack direction="row" alignItems="center" spacing={0.75}>
      <TurnButton label={t.review.previousPage} sign="‹" disabled={page <= first} onClick={() => onTurn(-1)} />
      <Typography level="body-sm" title={about ? t.review.aboutPages : undefined}>
        {about ? `≈ ${t.review.pageShort}` : t.review.pageShort}
      </Typography>
      <Input
        size="sm"
        value={typed ?? String(page)}
        sx={{ width: 52 }}
        slotProps={{ input: { inputMode: "numeric", "aria-label": t.review.pageLabel } }}
        onChange={(event) => setTyped(event.target.value)}
        onKeyDown={(event) => event.key === "Enter" && (event.target as HTMLElement).blur()}
        onBlur={() => {
          const wanted = Number(typed);
          if (typed !== null && Number.isInteger(wanted) && wanted > 0) onPage(wanted);
          setTyped(null);
        }}
      />
      <Typography level="body-sm">{t.review.ofPages(last)}</Typography>
      <TurnButton label={t.review.nextPage} sign="›" disabled={page >= last} onClick={() => onTurn(1)} />
    </Stack>
  );
}

function TurnButton(props: { label: string; sign: string; disabled: boolean; onClick: () => void }) {
  const { label, sign, disabled, onClick } = props;
  return (
    <Button size="sm" variant="outlined" color="neutral" aria-label={label} title={label} disabled={disabled} onClick={onClick}>
      {sign}
    </Button>
  );
}

// Where the arrow keys have their own use: typing, choosing from a list.
const OWN_ARROWS = "input, textarea, select, [role=combobox], [role=listbox], [role=option], [role=dialog]";

// Which pages were on screen, by document, while the window is open: numbers only.
const seenPages = new Map<string, Set<number>>();

/**
 * The page on screen, of the `[data-page]` parts inside `scroller` (below `heads` pixels
 * of headings), and which of `pages` have been there. `onScroll` goes on the scroller.
 */
export function usePages(
  scroller: RefObject<HTMLDivElement | null>,
  documentId: string,
  pages: readonly number[],
  heads: number,
  onSeen: (pages: number, of: number) => void,
  /** How far down the view the page on screen is looked for: 0 is its upper edge. */
  eye = 0,
) {
  const [page, setPage] = useState(1);
  const [seenNow, setSeenNow] = useState<ReadonlySet<number>>(new Set());
  // The page asked for, until the view is scrolled away: near the end of the document it
  // may not reach the top, and another page would count as the one on screen.
  const asked = useRef<{ page: number; top: number } | null>(null);
  const look = useCallback(() => {
    const box = scroller.current;
    if (box === null || pages.length === 0) return;
    const top = box.scrollTop + heads;
    const eyes = Math.max(top, box.scrollTop + eye * box.clientHeight);
    const middle = box.scrollTop + box.clientHeight / 2;
    const bottom = box.scrollTop + box.clientHeight;
    const seen = seenPages.get(documentId) ?? new Set<number>();
    let now: number | null = null;
    for (const part of box.querySelectorAll<HTMLElement>("[data-page]")) {
      const [start, end] = [part.offsetTop, part.offsetTop + part.offsetHeight];
      if (start > bottom) break;
      if (end <= top) continue;
      const number = Number(part.dataset.page);
      if (now === null || start <= eyes) now = number;
      // Seen: it fills the middle of the view, or all of the rest of it is in view.
      if (start <= middle ? end > middle || end <= bottom : end <= bottom) seen.add(number);
    }
    if (asked.current !== null && Math.abs(asked.current.top - box.scrollTop) > 1) asked.current = null;
    if (now !== null) setPage(asked.current?.page ?? now);
    seenPages.set(documentId, seen);
    setSeenNow((last) => (last.size === seen.size ? last : new Set(seen)));
    onSeen(pages.filter((p) => seen.has(p)).length, pages.length);
  }, [scroller, documentId, pages, heads, onSeen, eye]);
  useEffect(look, [look]);

  const timer = useRef<number | null>(null);
  const onScroll = useCallback(() => {
    // Not every page a quick scroll flies past: a look every now and then.
    timer.current ??= window.setTimeout(() => {
      timer.current = null;
      look();
    }, 250);
  }, [look]);
  useEffect(
    () => () => {
      window.clearTimeout(timer.current ?? undefined);
      timer.current = null;
    },
    [look],
  );

  /** Scroll to a page, `share` of its height down. */
  const toPage = useCallback(
    (wanted: number, share = 0) => {
      const box = scroller.current;
      const all = [...(box?.querySelectorAll<HTMLElement>("[data-page]") ?? [])];
      const part = all.find((p) => Number(p.dataset.page) >= wanted) ?? all[all.length - 1];
      if (box !== null && part !== undefined) {
        const number = Number(part.dataset.page);
        settle(box, () => {
          box.scrollTop = part.offsetTop - heads + 1 + share * part.offsetHeight;
          asked.current = { page: number, top: box.scrollTop };
        });
        setPage(number);
      }
    },
    [scroller, heads],
  );

  /** To the next page or the one before, of those shown. */
  const turn = useCallback(
    (by: 1 | -1) => {
      const parts = scroller.current?.querySelectorAll<HTMLElement>("[data-page]") ?? [];
      const others = [...parts].map((p) => Number(p.dataset.page)).filter((n) => (n - page) * by > 0);
      if (others.length > 0) toPage(by > 0 ? Math.min(...others) : Math.max(...others));
    },
    [scroller, page, toPage],
  );
  useEffect(() => {
    if (pages.length < 2) return; // the keys scroll a wide table sideways
    const keys = (event: KeyboardEvent) => {
      const by = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : null;
      // A chosen area is moved by the arrows, and has taken the key already.
      if (by === null || event.defaultPrevented) return;
      if (event.shiftKey || event.altKey || event.ctrlKey || event.metaKey) return;
      if (event.target instanceof Element && event.target.closest(OWN_ARROWS) !== null) return;
      event.preventDefault();
      turn(by);
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, [turn, pages]);
  return { page, seen: seenNow, look, onScroll, toPage, turn };
}
