// What the two views of the review (the text, the pages) share: walking through the
// places of a value, the page number, and which pages were on screen.
import Button from "@mui/joy/Button";
import Input from "@mui/joy/Input";
import Stack from "@mui/joy/Stack";
import Typography from "@mui/joy/Typography";
import { useCallback, useEffect, useRef, useState, type RefObject } from "react";

import type { DetectedEntity } from "../../api/types";
import { isHidden, type ValueGroup } from "../../review/model";
import { t } from "../../strings";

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

export function PageNumber({ page, last, onPage }: { page: number; last: number; onPage: (page: number) => void }) {
  const [typed, setTyped] = useState<string | null>(null);
  if (last <= 1) return null;
  return (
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
          if (typed !== null && Number.isInteger(wanted) && wanted > 0) onPage(wanted);
          setTyped(null);
        }}
      />
      <Typography level="body-sm">{t.review.ofPages(last)}</Typography>
    </Stack>
  );
}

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
    if (now !== null) setPage(now);
    seenPages.set(documentId, seen);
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
        box.scrollTop = part.offsetTop - heads + 1 + share * part.offsetHeight;
      }
    },
    [scroller, heads],
  );
  return { page, look, onScroll, toPage };
}
