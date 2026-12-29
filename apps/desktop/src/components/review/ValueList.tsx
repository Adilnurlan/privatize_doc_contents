import Box from "@mui/joy/Box";
import Button from "@mui/joy/Button";
import Card from "@mui/joy/Card";
import LinearProgress from "@mui/joy/LinearProgress";
import Option from "@mui/joy/Option";
import Select from "@mui/joy/Select";
import Sheet from "@mui/joy/Sheet";
import Stack from "@mui/joy/Stack";
import Switch from "@mui/joy/Switch";
import Typography from "@mui/joy/Typography";
import { useEffect, useMemo, useRef, useState } from "react";

import type { Block, DetectedEntity, PageArea } from "../../api/types";
import { isHidden, occurrences, OTHER, short, type ValueGroup } from "../../review/model";
import { LEAST_SEARCH } from "../../review/search";
import { ENTITY_ORDER, entityName, t } from "../../strings";
import { HitRows, type Search, SearchField } from "./Search";
import { ValueDetails } from "./ValueDetails";

/** Rows shown at first in each part of the list. */
const PAGE = 50;

interface Props {
  groups: ValueGroup[];
  blocks: Block[];
  types: string[];
  search: Search;
  selected: ValueGroup | null;
  current: DetectedEntity | null;
  busy: boolean;
  seen: { pages: number; of: number } | null;
  onSelect: (group: ValueGroup) => void;
  onHide: (groups: ValueGroup[], hidden: boolean) => void;
  onConfirm: (groups: ValueGroup[]) => void;
  onReplace: (entities: DetectedEntity[], replacement: string) => void;
  onAdd: (value: string, type: string) => void;
  /** Areas of pages painted over by hand; none for a document without pages. */
  areas: PageArea[];
  areaId: string | null;
  pages: number;
  onPages: boolean; // the pages are shown, not the text
  onArea: (area: PageArea) => void;
  onRemoveArea: (area: PageArea) => void;
}

/** What is hidden and what is not: one row for each value, however often it occurs. */
export function ValueList(props: Props) {
  const { groups, blocks, types, search, selected, busy, seen, onHide, onConfirm, areas } = props;
  const wanted = search.asked.toLocaleLowerCase();
  const [type, setType] = useState(OTHER); // of what is added: the one chosen last

  const key = selected?.key ?? null;
  const shown = useMemo(
    () =>
      wanted === ""
        ? groups
        : groups.filter(
            (g) =>
              g.key === key || // chosen in the document
              [g.label, ...g.variants].some((v) => v.toLocaleLowerCase().includes(wanted)),
          ),
    [groups, wanted, key],
  );
  const listed = useMemo(
    () => groups.some((g) => [g.label, ...g.variants].some((v) => v.toLocaleLowerCase() === wanted)),
    [groups, wanted],
  );
  // What will be hidden comes first: leaving it wrong costs less than missing it.
  const doubtful = shown
    .filter((g) => g.doubt !== null)
    .sort((a, b) => Number(a.doubt === "suggestion") - Number(b.doubt === "suggestion"));
  const byType = new Map<string, ValueGroup[]>();
  for (const g of shown) {
    if (g.doubt !== null) continue;
    byType.set(g.type, [...(byType.get(g.type) ?? []), g]);
  }
  const order = (type: string) => (ENTITY_ORDER.indexOf(type) + 1 || ENTITY_ORDER.length + 1);
  const categories = [...byType].sort(([a], [b]) => order(a) - order(b));

  const hidden = groups.filter((g) => g.hidden !== "none");
  const places = hidden.reduce((n, g) => n + g.entities.filter(isHidden).length, 0);
  const unconfirmed = groups.filter(
    (g) => g.doubt === null && g.entities.some((e) => e.status === "pending" && !e.suggestion),
  );

  // Another search is read from its start.
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (list.current !== null) list.current.scrollTop = 0;
  }, [wanted]);

  // The selected value into view, when it was chosen in the text.
  useEffect(() => {
    if (key === null) return;
    const frame = requestAnimationFrame(() => {
      window.document.querySelector("[data-selected-value]")?.scrollIntoView({ block: "nearest" });
    });
    return () => cancelAnimationFrame(frame);
  }, [key]);

  return (
    <Sheet
      variant="outlined"
      sx={{ borderRadius: "md", display: "flex", flexDirection: "column", minHeight: 0, overflow: "hidden" }}
    >
      <Stack spacing={1} sx={{ p: 1.5, borderBottom: "1px solid", borderColor: "divider" }}>
        <div data-testid="review-summary">
          <Typography level="title-lg">
            {t.review.willHide(
              t.review.values(hidden.length),
              areas.length > 0 ? t.review.areasCount(areas.length) : null,
            )}
          </Typography>
          <Typography level="body-xs">{t.review.willHideHint(t.review.places(places))}</Typography>
        </div>
        <SearchField search={search} />
      </Stack>

      <Box ref={list} sx={{ overflow: "auto", flex: 1, minHeight: 0, pb: 1 }} data-testid="value-list">
        {wanted.length >= LEAST_SEARCH && !listed && search.states.some((state) => state !== "hidden") && (
          <AddFound
            value={search.asked}
            blocks={blocks}
            types={types}
            type={type}
            onType={setType}
            busy={busy}
            onAdd={props.onAdd}
          />
        )}
        {doubtful.length > 0 && (
          <Box sx={{ backgroundColor: "primary.softBg", pb: 1 }} data-testid="doubtful">
            <Heading title={t.review.doubtful} count={doubtful.length}>
              {doubtful.length > 1 && (
                <Button size="sm" variant="plain" disabled={busy} onClick={() => onHide(doubtful, true)}>
                  {t.review.hideAll}
                </Button>
              )}
            </Heading>
            <Rows items={doubtful} selected={selected} render={(g) => <Doubtful key={g.key} group={g} {...props} />} />
          </Box>
        )}
        {areas.length > 0 && wanted === "" && <Areas {...props} />}
        {categories.map(([type, list]) => {
          const anyHidden = list.some((g) => g.hidden !== "none");
          return (
            <Box key={type} data-testid={`values-${type}`}>
              <Heading title={entityName(type)} count={list.length}>
                {list.length > 1 && wanted === "" && (
                  <Button
                    size="sm"
                    variant="plain"
                    disabled={busy}
                    onClick={() => onHide(list, !anyHidden)}
                  >
                    {anyHidden ? t.review.keepAll : t.review.hideAll}
                  </Button>
                )}
              </Heading>
              <Rows items={list} selected={selected} render={(g) => <Row key={g.key} group={g} {...props} />} />
            </Box>
          );
        })}
        {search.hits.length > 0 && (
          <>
            <Heading title={t.review.inTheText} count={`${search.hits.length}${search.more ? "+" : ""}`} />
            <HitRows search={search} />
          </>
        )}
        {groups.length === 0 && wanted === "" && (
          <Typography level="body-sm" sx={{ p: 1.5 }}>{t.review.empty}</Typography>
        )}
      </Box>

      <Stack spacing={0.75} sx={{ p: 1.5, borderTop: "1px solid", borderColor: "divider" }}>
        {unconfirmed.length > 0 && (
          <Button size="sm" variant="soft" disabled={busy} onClick={() => onConfirm(unconfirmed)} title={t.review.confirmHint}>
            {t.review.confirm(t.review.values(unconfirmed.length))}
          </Button>
        )}
        <Typography level="body-xs" title={t.review.noticeHint}>
          {props.onPages ? t.review.noticePage : t.review.notice}
        </Typography>
        {seen !== null && (
          <>
            <Typography level="body-xs" data-testid="pages-seen">
              {t.review.seen(seen.pages, seen.of)}
            </Typography>
            <LinearProgress determinate value={(100 * seen.pages) / seen.of} size="sm" />
          </>
        )}
      </Stack>
    </Sheet>
  );
}

/** The areas painted over by hand: a click goes to one on its page. */
function Areas({ areas, areaId, pages, onArea, onRemoveArea }: Props) {
  useEffect(() => {
    if (areaId !== null) {
      window.document.querySelector("[data-selected-area]")?.scrollIntoView({ block: "nearest" });
    }
  }, [areaId]);
  return (
    <Box data-testid="areas">
      <Heading title={t.review.areas} count={areas.length} />
      {areas.map((area, index) => {
        const on = area.id === areaId;
        return (
          <Stack
            key={area.id}
            direction="row"
            alignItems="center"
            sx={{ pl: 1.5, pr: 0.5, py: 0.25, ...frame(on) }}
            data-testid="area-row"
            data-selected-area={on ? "" : undefined}
          >
            <Go onClick={() => onArea(area)}>
              <Typography component="b" level="body-sm" textColor="text.primary" sx={{ fontWeight: 500, display: "block", lineHeight: 1.3 }}>
                {t.review.area(index + 1)}
              </Typography>
              <Typography level="body-xs">
                {area.page === null ? t.review.areaEverywhere(pages) : t.review.areaOn(area.page)}
              </Typography>
            </Go>
            <Button size="sm" variant="plain" color="neutral" onClick={() => onRemoveArea(area)}>
              {t.review.removeArea}
            </Button>
          </Stack>
        );
      })}
    </Box>
  );
}

function Heading({ title, count, children }: { title: string; count: number | string; children?: React.ReactNode }) {
  return (
    <Stack direction="row" alignItems="center" sx={{ pl: 1.5, pr: 0.5, pt: 1, minHeight: 40 }}>
      <Typography level="title-sm" sx={{ flex: 1 }}>
        {title} <Typography textColor="text.tertiary" fontWeight="normal">{count}</Typography>
      </Typography>
      {children}
    </Stack>
  );
}

/** The first rows, more on demand, and always the selected one. */
function Rows({
  items,
  selected,
  render,
}: {
  items: ValueGroup[];
  selected: ValueGroup | null;
  render: (group: ValueGroup) => React.ReactNode;
}) {
  const [limit, setLimit] = useState(PAGE);
  const index = items.findIndex((g) => g.key === selected?.key);
  const shown = items.slice(0, Math.max(limit, index + 1));
  return (
    <>
      {shown.map(render)}
      {shown.length < items.length && (
        <Button size="sm" variant="plain" sx={{ ml: 0.5 }} onClick={() => setLimit(shown.length + PAGE)}>
          {t.review.showMore(items.length - shown.length)}
        </Button>
      )}
    </>
  );
}

/** A row's text as a button. */
function Go({ onClick, children }: { onClick: () => void; children: React.ReactNode }) {
  return (
    <Box
      component="button"
      type="button"
      onClick={onClick}
      sx={{
        all: "unset",
        flex: 1,
        minWidth: 0,
        cursor: "pointer",
        borderRadius: "sm",
        "&:hover b": { textDecoration: "underline" },
        "&:focus-visible": { outline: "2px solid", outlineColor: "focusVisible" },
      }}
    >
      {children}
    </Box>
  );
}

/** The value as a button: a click goes to it in the document. */
function Value({ group, note, onSelect }: { group: ValueGroup; note: string; onSelect: Props["onSelect"] }) {
  return (
    <Go onClick={() => onSelect(group)}>
      <Typography
        component="b"
        level="body-sm"
        textColor={group.hidden === "none" && group.doubt === null ? "text.tertiary" : "text.primary"}
        sx={{ fontWeight: 500, overflowWrap: "anywhere", display: "block", lineHeight: 1.3 }}
      >
        {short(group.label, 160)}
      </Typography>
      <Typography level="body-xs">{note}</Typography>
    </Go>
  );
}

function frame(selected: boolean) {
  return { boxShadow: selected ? "inset 0 0 0 2px var(--joy-palette-primary-solidBg)" : "none" };
}

type RowProps = Props & { group: ValueGroup };

function Row({ group, selected, current, busy, onSelect, onHide, onReplace }: RowProps) {
  const on = group.key === selected?.key;
  const state = t.review.state[group.hidden];
  return (
    <Box
      sx={{ px: 1.5, py: 0.75, ...frame(on) }}
      data-testid="value-row"
      data-hidden={group.hidden}
      data-selected-value={on ? "" : undefined}
    >
      <Stack direction="row" spacing={1} alignItems="center">
        <Value group={group} note={t.review.places(group.entities.length)} onSelect={onSelect} />
        <Switch
          size="sm"
          checked={group.hidden !== "none"}
          disabled={busy}
          onChange={() => onHide([group], group.hidden !== "all")}
          startDecorator={<Typography level="body-xs">{state}</Typography>}
          slotProps={{ input: { role: "switch", "aria-label": t.review.hideValue(short(group.label)) } }}
        />
      </Stack>
      {on && current !== null && (
        <ValueDetails group={group} current={current} busy={busy} onReplace={onReplace} />
      )}
    </Box>
  );
}

function Doubtful({ group, selected, current, busy, onSelect, onHide, onReplace }: RowProps) {
  const on = group.key === selected?.key;
  const note = `${entityName(group.type)}, ${t.review.places(group.entities.length)}`;
  return (
    <Card
      size="sm"
      sx={{ mx: 1, mb: 0.75, gap: 0.75, ...frame(on) }}
      data-testid="value-row"
      data-hidden={group.hidden}
      data-selected-value={on ? "" : undefined}
    >
      <Stack direction="row">
        <Value group={group} note={note} onSelect={onSelect} />
      </Stack>
      <Typography level="body-xs">{t.review.doubt[group.doubt!]}</Typography>
      <Stack direction="row" spacing={1}>
        <Button size="sm" variant="outlined" disabled={busy} onClick={() => onHide([group], true)}>
          {t.review.hide}
        </Button>
        <Button
          size="sm"
          variant="outlined"
          color="neutral"
          disabled={busy}
          onClick={() => onHide([group], false)}
        >
          {t.review.keep}
        </Button>
      </Stack>
      {on && current !== null && (
        <ValueDetails group={group} current={current} busy={busy} onReplace={onReplace} />
      )}
    </Card>
  );
}

/** A value that stands in the text but not in the list: what the detection missed. */
function AddFound({
  value,
  blocks,
  types,
  type,
  onType,
  busy,
  onAdd,
}: {
  value: string;
  blocks: Block[];
  types: string[];
  type: string;
  onType: (type: string) => void;
  busy: boolean;
  onAdd: (value: string, type: string) => void;
}) {
  const found = useMemo(() => occurrences(blocks, value, type), [blocks, value, type]);
  if (found === 0) return null; // a part of a word: only whole words are hidden
  return (
    <Card size="sm" variant="outlined" sx={{ m: 1.5 }} data-testid="add-value">
      <Typography level="body-sm" sx={{ overflowWrap: "anywhere" }}>
        {t.review.inText(short(value), t.review.places(found))}
      </Typography>
      <TypeSelect types={types} value={type} onChange={onType} />
      <Button size="sm" disabled={busy} onClick={() => onAdd(value, type)}>
        {t.review.hideEverywhere}
      </Button>
    </Card>
  );
}

export function TypeSelect({
  types,
  value,
  onChange,
}: {
  types: string[];
  value: string;
  onChange: (type: string) => void;
}) {
  return (
    <Select
      size="sm"
      value={value}
      onChange={(_, next) => next !== null && onChange(next)}
      sx={{ minWidth: 150 }}
      aria-label={t.review.type}
    >
      {types.map((name) => (
        <Option key={name} value={name}>{entityName(name)}</Option>
      ))}
    </Select>
  );
}
