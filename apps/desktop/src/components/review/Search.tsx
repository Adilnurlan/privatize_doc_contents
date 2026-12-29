// The search in the document: the field with its arrows, and the places found in the text.
import Box from "@mui/joy/Box";
import Button from "@mui/joy/Button";
import IconButton from "@mui/joy/IconButton";
import Input from "@mui/joy/Input";
import Stack from "@mui/joy/Stack";
import Typography from "@mui/joy/Typography";
import { type KeyboardEvent, memo, useEffect, useRef, useState } from "react";

import type { Block } from "../../api/types";
import { MAX_VALUE, short } from "../../review/model";
import { excerpt, type Hit, type HitState, LEAST_SEARCH, type SearchText } from "../../review/search";
import { t } from "../../strings";

/** A search as the review shows it. */
export interface Search {
  /** What is typed, and what was looked for: the same but for a moment. */
  typed: string;
  asked: string;
  text: SearchText;
  hits: readonly Hit[];
  more: boolean;
  states: readonly HitState[];
  at: number; // the hit to go on from
  now: Now | null; // the one being looked at
  onType: (text: string) => void;
  onGo: (index: number) => void;
}

/** The hit being looked at; `turn` differs each time it is gone to. */
export interface Now {
  index: number;
  hit: Hit;
  turn: number;
}

const MAC = /Mac/.test(navigator.platform);

/** Where a block is, for a person: a page, a sheet and cell, a comment. */
function whereOf({ kind, origin }: Block): string {
  const parts = [
    origin.page !== null
      ? t.review.page(origin.page)
      : origin.about_page !== null
        ? t.review.aboutPage(origin.about_page)
        : "",
    origin.sheet !== null ? `«${origin.sheet}»` : "",
    origin.sheet !== null ? (origin.cell ?? "") : "",
    // A cell has its place already; so has the text of a scanned page.
    kind === "table_cell" || (kind === "image_text" && origin.page !== null) ? "" : (t.review.kinds[kind] ?? ""),
  ];
  return parts.filter(Boolean).join(", ");
}

const blockOf = (text: SearchText, hit: Hit) => text.blocks[text.numbers.get(hit[0].block)!];

export function SearchField({ search }: { search: Search }) {
  const { typed, asked, text, hits, more, at, onType, onGo } = search;
  const input = useRef<HTMLInputElement>(null);

  // As in every program: the search is one key away, wherever the person is.
  useEffect(() => {
    const keys = (event: globalThis.KeyboardEvent) => {
      const held = MAC ? event.metaKey && !event.ctrlKey : event.ctrlKey && !event.metaKey;
      // By the key, not its letter: that is "а" on a Russian keyboard.
      if (!held || event.altKey || event.shiftKey || event.code !== "KeyF") return;
      event.preventDefault();
      input.current?.focus();
      input.current?.select();
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, []);

  const step = (by: number) => hits.length > 0 && onGo((at + by + hits.length) % hits.length);
  const keys = (event: KeyboardEvent) => {
    if (event.nativeEvent.isComposing) return;
    if (event.key === "Enter") step(event.shiftKey ? -1 : 1);
    else if (event.key === "Escape") onType("");
    else return;
    event.preventDefault();
  };
  const where = hits.length > 0 ? whereOf(blockOf(text, hits[at])) : "";
  return (
    <>
      <Input
        size="sm"
        type="search"
        value={typed}
        placeholder={t.review.search}
        sx={{ "& input::-webkit-search-cancel-button": { display: "none" } }}
        slotProps={{ input: { ref: input, maxLength: MAX_VALUE, "aria-label": t.review.search } }}
        onChange={(event) => onType(event.target.value)}
        onKeyDown={keys}
        endDecorator={
          typed === "" ? (
            <Typography component="kbd" level="body-xs" sx={{ fontFamily: "inherit" }}>
              {MAC ? "⌘F" : "Ctrl F"}
            </Typography>
          ) : (
            <IconButton
              size="sm"
              variant="plain"
              aria-label={t.review.clearSearch}
              onClick={() => {
                onType("");
                input.current?.focus();
              }}
            >
              ×
            </IconButton>
          )
        }
      />
      {asked.length >= LEAST_SEARCH && (
        <Stack direction="row" alignItems="center" spacing={0.75} data-testid="search-walk">
          {([-1, 1] as const).map((by) => (
            <Button
              key={by}
              size="sm"
              variant="outlined"
              color="neutral"
              aria-label={by < 0 ? t.review.previousHit : t.review.nextHit}
              disabled={hits.length < 2}
              onClick={() => step(by)}
            >
              {by < 0 ? "←" : "→"}
            </Button>
          ))}
          <Typography level="body-sm" aria-live="polite">
            {hits.length === 0
              ? t.review.notInText
              : [t.review.of(at + 1, hits.length) + (more ? "+" : ""), where].filter(Boolean).join(", ")}
          </Typography>
        </Stack>
      )}
    </>
  );
}

/** Rows shown at first. */
const PAGE = 50;

/** The places in the text, each with the words around it; a click goes to one. */
export function HitRows({ search }: { search: Search }) {
  const { asked, text, hits, more, states, at, now, onGo } = search;
  const [open, setOpen] = useState({ asked, limit: PAGE });
  const limit = Math.max(open.asked === asked ? open.limit : PAGE, at + 1);

  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (now !== null) list.current?.querySelector("[aria-current=true]")?.scrollIntoView({ block: "nearest" });
  }, [now]);

  return (
    <div ref={list} data-testid="hits">
      {hits.slice(0, limit).map((hit, index) => (
        <HitRow key={index} index={index} text={text} hit={hit} state={states[index]} on={index === now?.index} onGo={onGo} />
      ))}
      {limit < hits.length ? (
        <Button size="sm" variant="plain" sx={{ ml: 0.5 }} onClick={() => setOpen({ asked, limit: limit + PAGE })}>
          {t.review.showMore(hits.length - limit)}
        </Button>
      ) : (
        more && <Typography level="body-xs" sx={{ px: 1.5, py: 0.5 }}>{t.review.firstHits(hits.length)}</Typography>
      )}
    </div>
  );
}

interface RowProps {
  index: number;
  text: SearchText;
  hit: Hit;
  state: HitState;
  on: boolean;
  onGo: (index: number) => void;
}

const HitRow = memo(function HitRow({ index, text, hit, state, on, onGo }: RowProps) {
  const { before, match, after } = excerpt(text, hit);
  const where = whereOf(blockOf(text, hit));
  return (
    <Box
      component="button"
      type="button"
      aria-current={on}
      data-testid="hit"
      data-state={state}
      onClick={() => onGo(index)}
      sx={{
        all: "unset",
        display: "block",
        boxSizing: "border-box",
        width: "100%",
        px: 1.5,
        py: 0.5,
        cursor: "pointer",
        "&:hover": { backgroundColor: "background.level1" },
        "&[aria-current=true], &:focus-visible": { boxShadow: "inset 0 0 0 2px var(--joy-palette-primary-solidBg)" },
      }}
    >
      <Typography component="span" level="body-sm" textColor="text.primary" sx={{ display: "block", lineHeight: 1.35, overflowWrap: "anywhere" }}>
        {before}
        <Box component="mark" sx={{ backgroundColor: "primary.softActiveBg", color: "inherit", borderRadius: "2px" }}>
          {short(match, 160)}
        </Box>
        {after}
      </Typography>
      <Typography component="span" level="body-xs" sx={{ display: "block" }}>
        {[where, t.review.hitState[state]].filter(Boolean).join(", ")}
      </Typography>
    </Box>
  );
});
