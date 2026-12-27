// Every page, small: where something was found or painted over, which pages were on
// screen, and the way to any of them.
import Sheet from "@mui/joy/Sheet";
import { memo, type ReactNode, type RefObject, useEffect, useMemo, useRef } from "react";

import { useThumbnail } from "../../api/review";
import type { Block, DetectedEntity, PageArea, PageSize } from "../../api/types";
import type { Mark } from "../../review/areas";
import { blocksOf, type Part } from "../../review/layout";
import { isHidden } from "../../review/model";
import { HEIGHT, sketch, WIDTH as SKETCH } from "../../review/sketch";
import { t } from "../../strings";
import { place } from "./place";
import { useNear } from "./useNear";

const WIDTH = 64; // pixels, on screen
const SCROLLER = "[data-testid=thumbnails]";

interface Props {
  documentId: string;
  sizes: readonly PageSize[];
  marks: ReadonlyMap<number, Mark[]>;
  areas: readonly PageArea[][]; // by page
  page: number; // the one on screen
  seen: ReadonlySet<number>;
  onPage: (page: number) => void;
}

export function Thumbnails({ documentId, sizes, marks, areas, page, seen, onPage }: Props) {
  return (
    <Strip page={page}>
      {sizes.map((size, i) => (
        <Thumbnail
          key={i}
          documentId={documentId}
          number={i + 1}
          size={size}
          marks={marks.get(i + 1)}
          areas={areas[i]}
          current={page === i + 1}
          seen={seen.has(i + 1)}
          onPage={onPage}
        />
      ))}
    </Strip>
  );
}

function Strip({ page, children }: { page: number; children: ReactNode }) {
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    list.current?.querySelector("[aria-current]")?.scrollIntoView({ block: "nearest" });
  }, [page]);
  return (
    <Sheet ref={list} role="group" variant="soft" aria-label={t.review.thumbnails} data-testid="thumbnails" sx={STRIP}>
      {children}
    </Sheet>
  );
}

interface ThumbnailProps {
  documentId: string;
  number: number;
  size: PageSize;
  marks: Mark[] | undefined;
  areas: PageArea[];
  current: boolean;
  seen: boolean;
  onPage: (page: number) => void;
}

const Thumbnail = memo(function Thumbnail(props: ThumbnailProps) {
  const { documentId, number, size, marks = [], areas, current, seen, onPage } = props;
  const element = useRef<HTMLButtonElement>(null);
  const near = useNear(element, SCROLLER, "200px 0px");
  const picture = useThumbnail(documentId, number, near);
  const hidden = marks.filter(({ entity }) => isHidden(entity));
  const label = t.review.thumbnail(number, seen, new Set(hidden.map((m) => m.entity.id)).size, areas.length);
  return (
    <Small element={element} ratio={size.width / size.height} {...{ number, label, seen, current, onPage }}>
      {picture.data !== undefined && <img src={picture.data} alt="" draggable={false} />}
      {hidden.map(({ place: at }, i) => (
        <b key={i} className="found" style={place(at)} />
      ))}
      {areas.map((area) => (
        <b key={area.id} className="painted" style={place(area)} />
      ))}
    </Small>
  );
});

interface SmallProps {
  element: RefObject<HTMLButtonElement | null>;
  number: number;
  ratio: number; // width to height
  label: string;
  seen: boolean;
  current: boolean;
  onPage: (page: number) => void;
  children: ReactNode;
}

function Small({ element, number, ratio, label, seen, current, onPage, children }: SmallProps) {
  return (
    <button
      ref={element}
      type="button"
      data-testid={`thumbnail-${number}`}
      data-seen={seen}
      aria-label={label}
      aria-current={current ? "page" : undefined}
      title={label}
      // One stop for the Tab key, not one for every page.
      tabIndex={current ? 0 : -1}
      onClick={() => onPage(number)}
    >
      <span className="number">
        {number}
        <i>{seen ? "✓" : ""}</i>
      </span>
      <span className="small" style={{ width: WIDTH, aspectRatio: ratio }}>
        {children}
      </span>
    </button>
  );
}

interface SketchesProps {
  parts: readonly Part[]; // one for each page
  byBlock: ReadonlyMap<string, DetectedEntity[]>;
  page: number;
  seen: ReadonlySet<number>;
  onPage: (page: number) => void;
}

/** The same for a document whose pages cannot be drawn (DOCX): where its text stands. */
export function Sketches({ parts, byBlock, page, seen, onPage }: SketchesProps) {
  return (
    <Strip page={page}>
      {parts.map((part) => (
        <SketchedPage
          key={part.key}
          part={part}
          byBlock={byBlock}
          current={page === part.page}
          seen={seen.has(part.page!)}
          onPage={onPage}
        />
      ))}
    </Strip>
  );
}

interface SketchedPageProps {
  part: Part;
  byBlock: ReadonlyMap<string, DetectedEntity[]>;
  current: boolean;
  seen: boolean;
  onPage: (page: number) => void;
}

const SketchedPage = memo(function SketchedPage({ part, byBlock, current, seen, onPage }: SketchedPageProps) {
  const element = useRef<HTMLButtonElement>(null);
  const near = useNear(element, SCROLLER, "200px 0px");
  const hidden = useMemo(() => {
    const of = (block: Block) => (byBlock.get(block.id) ?? []).filter(isHidden);
    return { of, count: blocksOf(part).reduce((n, b) => n + of(b).length, 0) };
  }, [part, byBlock]);
  const drawn = useMemo(
    () => (near ? sketch(part, (block) => hidden.of(block).map((e) => [e.start, e.end])) : null),
    [near, part, hidden],
  );
  const label = t.review.thumbnail(part.page!, seen, hidden.count, 0);
  return (
    <Small element={element} number={part.page!} ratio={SKETCH / HEIGHT} {...{ label, seen, current, onPage }}>
      {drawn !== null && (
        <svg viewBox={`0 0 ${SKETCH} ${HEIGHT}`} aria-hidden>
          <path d={drawn.grid} fill="#b9c0c8" />
          <path d={drawn.words} fill="#8a929b" />
          <path d={drawn.found} fill={FOUND} />
        </svg>
      )}
    </Small>
  );
});

const FOUND = "#f09000";

const STRIP = {
  flex: "none",
  position: "relative",
  overflowY: "auto",
  overflowX: "hidden",
  borderRadius: "sm",
  width: 116,
  py: 0.5,
  "& button": {
    display: "flex",
    alignItems: "flex-start",
    gap: 0.75,
    width: "100%",
    p: "5px 6px",
    border: 0,
    font: "inherit",
    color: "text.secondary",
    background: "none",
    cursor: "pointer",
    // Its neighbours stay in view as well.
    scrollMarginBlock: "60px",
  },
  "& button:hover .small": { boxShadow: "0 0 0 2px var(--joy-palette-neutral-outlinedBorder)" },
  "& button:focus-visible": { outline: "2px solid var(--joy-palette-focusVisible)", outlineOffset: "-2px" },
  "& .number": { width: 24, flex: "none", textAlign: "right", fontSize: "xs", lineHeight: 1.3 },
  "& .number i": { display: "block", fontStyle: "normal", color: "success.plainColor" },
  "& [data-seen=false] .number": { fontWeight: "lg", color: "text.primary" },
  "& .small": {
    position: "relative",
    flex: "none",
    display: "block",
    overflow: "hidden",
    backgroundColor: "#fff", // paper, in the dark theme too
    boxShadow: "xs",
  },
  "& button[aria-current] .small": { boxShadow: "0 0 0 2px var(--joy-palette-primary-solidBg)" },
  "& img, & svg": { position: "absolute", inset: 0, width: "100%", height: "100%", display: "block" },
  "& b": { position: "absolute" },
  // A line of text is about a pixel high here.
  "& .found": { minWidth: 4, minHeight: 3, backgroundColor: FOUND },
  "& .painted": { minWidth: 3, minHeight: 3, backgroundColor: "#111" },
} as const;
