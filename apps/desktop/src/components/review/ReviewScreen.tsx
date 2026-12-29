import Alert from "@mui/joy/Alert";
import Box from "@mui/joy/Box";
import Button from "@mui/joy/Button";
import CircularProgress from "@mui/joy/CircularProgress";
import Snackbar from "@mui/joy/Snackbar";
import Stack from "@mui/joy/Stack";
import ToggleButtonGroup from "@mui/joy/ToggleButtonGroup";
import Typography from "@mui/joy/Typography";
import { useCallback, useDeferredValue, useMemo, useState } from "react";

import { errorBody } from "../../api/client";
import { useDocument } from "../../api/documents";
import { useAddManual, useAreas, useBlocks, useDecide, useEntities, useFormatting, useHitPlaces, useLayout, useSetAreas } from "../../api/review";
import type { Decision, DetectedEntity, Formatting, PageArea, Place, ReviewStatus } from "../../api/types";
import {
  groupKey,
  inDocumentOrder,
  isHidden,
  OTHER,
  QR_CODE,
  short,
  valueGroups,
  type ValueGroup,
} from "../../review/model";
import { hitStates, search, searchText, spansOf } from "../../review/search";
import type { Mode } from "../../settings";
import { ENTITY_ORDER, errorText, t } from "../../strings";
import type { Upload } from "../DocumentCard";
import { DocumentPicker } from "../DocumentPicker";
import { BeforeAfter } from "./BeforeAfter";
import { PageView, type AreaTarget } from "./PageView";
import type { Now, Search } from "./Search";
import type { Target } from "./toolbar";
import { ValueList } from "./ValueList";

interface Props {
  uploads: Upload[];
  documentId: string | null;
  onDocument: (id: string) => void;
  onExport: (id: string) => void;
  types: string[]; // what the engine looks for
  mode: Mode;
  onMode: (mode: Mode) => void;
}

export function ReviewScreen({ uploads, documentId, onDocument, onExport, types, mode, onMode }: Props) {
  return (
    <Stack spacing={1.5} sx={{ height: "100%", minHeight: 0 }}>
      <Stack direction="row" spacing={2} alignItems="center">
        <Typography level="h3" sx={{ flex: 1 }}>{t.review.title}</Typography>
        <DocumentPicker uploads={uploads} documentId={documentId} onDocument={onDocument} />
        {documentId !== null && (
          <Button size="sm" onClick={() => onExport(documentId)}>{t.review.toExport}</Button>
        )}
      </Stack>
      {documentId === null ? (
        <Typography level="body-md">{t.review.noDocument}</Typography>
      ) : (
        <Review key={documentId} documentId={documentId} types={types} mode={mode} onMode={onMode} />
      )}
    </Stack>
  );
}

interface Message {
  text: string;
  color: "neutral" | "warning" | "danger";
  undo?: () => void; // puts the last change back
}

type Kind = "pages" | "text";

const FORMATTED = new Set(["docx", "xlsx"]);
const PLAIN: Formatting = {};
const NO_AREAS: PageArea[] = [];

// Kept while the window is open, so that every document opens in the view chosen last.
let lastKind: Kind = "pages";

interface ReviewProps {
  documentId: string;
  types: string[];
  mode: Mode;
  onMode: (mode: Mode) => void;
}

function Review({ documentId, types: sought, mode, onMode }: ReviewProps) {
  // What can be marked by hand: any text at all comes first, then as in the list.
  const types = useMemo(
    () => [OTHER, ...ENTITY_ORDER.filter((x) => x !== OTHER && x !== QR_CODE && sought.includes(x)),
      ...sought.filter((x) => !ENTITY_ORDER.includes(x))],
    [sought],
  );
  const document = useDocument(documentId, true);
  const ready = document.data?.status === "ready";
  const blocks = useBlocks(ready ? documentId : null);
  const entities = useEntities(ready ? documentId : null);
  const decide = useDecide(documentId);
  const add = useAddManual(documentId);
  const layout = useLayout(ready ? documentId : null);
  const areas = useAreas(ready ? documentId : null);
  const setAreas = useSetAreas(documentId);
  const looks = FORMATTED.has(document.data?.format ?? "");
  const formatting = useFormatting(ready && looks ? documentId : null);

  const [kind, setKind] = useState<Kind>(lastKind);
  const [target, setTarget] = useState<Target | null>(null);
  const [area, setArea] = useState<AreaTarget | null>(null);
  const [message, setMessage] = useState<Message | null>(null);
  const [seen, setSeen] = useState<{ pages: number; of: number } | null>(null);

  const ordered = useMemo(
    () => inDocumentOrder(entities.data ?? [], blocks.data ?? []),
    [entities.data, blocks.data],
  );
  const groups = useMemo(() => valueGroups(ordered), [ordered]);
  const current = ordered.find((e) => e.id === target?.id) ?? null;
  const key = current === null ? null : groupKey(current);
  const group = groups.find((g) => g.key === key) ?? null;

  const fail = (error: unknown) => {
    const { code, message: text } = errorBody(error);
    setMessage({ text: errorText(code, text), color: "danger" });
  };

  /** One decision for these detections; the message about it can put them back. */
  const setStatus = (list: DetectedEntity[], status: ReviewStatus, text: string) => {
    const changed = list.filter((e) => e.status !== status);
    if (changed.length === 0) return;
    const as = (e: DetectedEntity, s: ReviewStatus): Decision => ({
      entity_id: e.id,
      status: s,
      scope: "one",
    });
    const undo = changed.map((e) => as(e, e.status));
    decide.mutate(changed.map((e) => as(e, status)), {
      onSuccess: () =>
        setMessage({ text, color: "neutral", undo: () => decide.mutate(undo, { onError: fail }) }),
      onError: fail,
    });
  };

  const hide = (list: ValueGroup[], hidden: boolean) => {
    const all = list.flatMap((g) => g.entities);
    const what = list.length === 1 ? short(list[0].label) : t.review.values(list.length);
    setStatus(
      all,
      hidden ? "approved" : "rejected",
      hidden ? t.review.nowHidden(what, all.length) : t.review.nowKept(what, all.length),
    );
  };

  const hideHere = (entity: DetectedEntity, hidden: boolean) =>
    setStatus(
      [entity],
      hidden ? "approved" : "rejected",
      hidden ? t.review.nowHidden(short(entity.original_text), 1) : t.review.nowKept(short(entity.original_text), 1),
    );

  const confirm = (list: ValueGroup[]) =>
    setStatus(
      list.flatMap((g) => g.entities).filter(isHidden),
      "approved",
      t.review.confirmed(t.review.values(list.length)),
    );

  // One value, one replacement: every detection of it gets it, each keeping its decision.
  const replace = (list: DetectedEntity[], replacement: string) =>
    decide.mutate(
      list.map((e) => ({ entity_id: e.id, status: e.status, replacement, scope: "one" })),
      { onError: fail },
    );

  const addValue = (value: string, type: string) =>
    add.mutate(
      { value, entity_type: type },
      {
        onSuccess: (n) =>
          setMessage(
            n > 0
              ? { text: t.review.nowHidden(short(value), n), color: "neutral" }
              : { text: t.review.notFound(short(value)), color: "warning" },
          ),
        onError: fail,
      },
    );

  const painted = areas.data ?? NO_AREAS;
  const paint = (next: PageArea[], text: string) => {
    const undo = () => {
      setArea(null);
      setAreas.mutate(painted, { onError: fail });
    };
    setAreas.mutate(next, { onError: fail });
    setMessage({ text, color: "neutral", undo });
  };
  const removeArea = (removed: PageArea) => {
    if (area?.id === removed.id) setArea(null);
    paint(painted.filter((a) => a.id !== removed.id), t.review.areaRemoved);
  };
  const choose = (next: Kind) => {
    lastKind = next;
    setKind(next);
  };

  // One thing is looked at a time: a value, an area, or a place of the search.
  const goToValue = useCallback((id: string, from: Target["from"]) => {
    setArea(null);
    setWalk((last) => ({ ...last, on: false }));
    setTarget({ id, from });
  }, []);
  const pickInText = useCallback((id: string) => goToValue(id, "text"), [goToValue]);
  const goToArea = useCallback((next: AreaTarget | null) => {
    setArea(next);
    if (next !== null) setWalk((last) => ({ ...last, on: false }));
  }, []);

  // --- the search in the document
  const [typed, setTyped] = useState("");
  const asked = useDeferredValue(typed.trim()); // a long document must not hold up typing
  const [walk, setWalk] = useState({ asked: "", at: 0, on: false, turn: 0 });
  const text = useMemo(() => searchText(blocks.data ?? []), [blocks.data]);
  const { hits, more } = useMemo(() => search(text, asked), [text, asked]);
  const at = Math.max(0, Math.min(walk.at, hits.length - 1));
  // What is typed may not have been looked for yet.
  const [on, turn] = [walk.on && walk.asked === asked, walk.turn];
  const now = useMemo<Now | null>(
    () => (on && hits.length > 0 ? { index: at, hit: hits[at], turn } : null),
    [on, hits, at, turn],
  );
  const spans = useMemo(() => spansOf(hits, text.blocks), [hits, text]);
  const paged = (layout.data?.pages.length ?? 0) > 0;
  const found = useHitPlaces(documentId, asked, useMemo(() => spans.map((s) => s.span), [spans]), paged);
  const hitPlaces = useMemo<Place[][] | null>(() => {
    if (found.data === undefined) return null;
    const result: Place[][] = hits.map(() => []);
    spans.forEach(({ hit }, i) => result[hit].push(...(found.data[i] ?? [])));
    return result;
  }, [hits, spans, found.data]);
  const states = useMemo(
    () => hitStates(hits, text.blocks, ordered, painted, hitPlaces ?? []),
    [hits, text, ordered, painted, hitPlaces],
  );
  const looking: Search = {
    typed, asked, text, hits, more, states, at, now,
    onType: (next) => {
      setTyped(next);
      setTarget(null);
      setArea(null);
      // Another search starts at its first place.
      setWalk((last) =>
        last.asked === next.trim() ? last : { asked: next.trim(), at: 0, on: true, turn: last.turn + 1 },
      );
    },
    onGo: useCallback((index: number) => {
      setTarget(null);
      setArea(null);
      setWalk((last) => ({ ...last, at: index, on: true, turn: last.turn + 1 }));
    }, []),
  };
  const onSeen = useCallback((pages: number, of: number) => setSeen({ pages, of }), []);

  const failure = document.error ?? blocks.error ?? entities.error ?? layout.error ?? areas.error;
  if (failure) {
    const { code, message: text } = errorBody(failure);
    return <Alert color="danger">{errorText(code, text)}</Alert>;
  }
  if (document.data !== undefined && !ready) {
    return <Alert color="neutral">{t.review.notReady}</Alert>;
  }
  if (
    blocks.data === undefined ||
    entities.data === undefined ||
    layout.data === undefined ||
    areas.data === undefined ||
    formatting.isLoading // when it fails, the text is shown without it
  ) {
    return <CircularProgress size="sm" />;
  }

  const busy = decide.isPending || add.isPending;
  const pages = layout.data.pages;
  const onPages = pages.length > 0 && kind === "pages";
  const kinds = pages.length > 0 && (
    <ToggleButtonGroup
      size="sm"
      value={kind}
      onChange={(_, next) => next !== null && choose(next)}
      aria-label={t.review.kind}
    >
      <Button value="pages">{t.review.pagesKind}</Button>
      <Button value="text">{t.review.textKind}</Button>
    </ToggleButtonGroup>
  );
  return (
    <Box
      sx={{
        display: "grid",
        gridTemplateColumns: "310px minmax(0, 1fr)",
        gridTemplateRows: "minmax(0, 1fr)",
        gap: 1.5,
        flex: 1,
        minHeight: 0,
      }}
    >
      <ValueList
        groups={groups}
        blocks={blocks.data}
        types={types}
        search={looking}
        selected={group}
        current={current}
        busy={busy}
        seen={seen}
        areas={painted}
        areaId={area?.id ?? null}
        pages={pages.length}
        onPages={onPages}
        onArea={(a) => {
          choose("pages");
          setTarget(null);
          goToArea({ id: a.id, page: a.page, from: "list" });
        }}
        onRemoveArea={removeArea}
        onSelect={(g) => goToValue(g.entities[0].id, "list")}
        onHide={hide}
        onConfirm={confirm}
        onReplace={replace}
        onAdd={addValue}
      />
      {onPages ? (
        <PageView
          documentId={documentId}
          layout={layout.data}
          entities={ordered}
          group={group}
          target={target}
          busy={busy}
          areas={painted}
          area={area}
          mode={mode}
          onMode={onMode}
          hits={hits}
          states={states}
          places={hitPlaces}
          now={now}
          onArea={goToArea}
          onPaint={paint}
          onRemoveArea={removeArea}
          onPick={pickInText}
          onStep={(id) => goToValue(id, "list")}
          onHideHere={hideHere}
          onSeen={onSeen}
        >
          {kinds}
        </PageView>
      ) : (
        <BeforeAfter
          documentId={documentId}
          blocks={blocks.data}
          formatting={formatting.data ?? PLAIN}
          flow={document.data?.format === "pdf"}
          entities={ordered}
          types={types}
          group={group}
          target={target}
          hits={hits}
          now={now}
          busy={busy}
          mode={mode}
          onMode={onMode}
          onPick={pickInText}
          onStep={(id) => goToValue(id, "list")}
          onHideHere={hideHere}
          onAdd={addValue}
          onSeen={onSeen}
        >
          {kinds}
        </BeforeAfter>
      )}
      <Snackbar
        open={message !== null}
        autoHideDuration={8000}
        color={message?.color ?? "neutral"}
        variant="soft"
        onClose={(_, reason) => reason !== "clickaway" && setMessage(null)}
        data-testid="review-message"
        endDecorator={
          message?.undo !== undefined && (
            <Button
              size="sm"
              variant="plain"
              disabled={busy}
              onClick={() => {
                message.undo!();
                setMessage(null);
              }}
            >
              {t.review.undo}
            </Button>
          )
        }
      >
        <span style={{ overflowWrap: "anywhere" }}>{message?.text}</span>
      </Snackbar>
    </Box>
  );
}
