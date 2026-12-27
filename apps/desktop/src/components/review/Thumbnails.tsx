// Every page, small: where something was found or painted over, which pages were on
// screen, and the way to any of them.
import Sheet from "@mui/joy/Sheet";
import { memo, useEffect, useRef } from "react";

import { useThumbnail } from "../../api/review";
import type { PageArea, PageSize } from "../../api/types";
import type { Mark } from "../../review/areas";
import { isHidden } from "../../review/model";
import { t } from "../../strings";
import { place } from "./place";
import { useNear } from "./useNear";

const WIDTH = 64; // pixels, on screen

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
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    list.current?.querySelector("[aria-current]")?.scrollIntoView({ block: "nearest" });
  }, [page]);
  return (
    <Sheet ref={list} role="group" variant="soft" aria-label={t.review.thumbnails} data-testid="thumbnails" sx={STRIP}>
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
  const near = useNear(element, "[data-testid=thumbnails]", "200px 0px");
  const picture = useThumbnail(documentId, number, near);
  const hidden = marks.filter(({ entity }) => isHidden(entity));
  const label = t.review.thumbnail(number, seen, new Set(hidden.map((m) => m.entity.id)).size, areas.length);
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
      <span className="small" style={{ width: WIDTH, aspectRatio: `${size.width} / ${size.height}` }}>
        {picture.data !== undefined && <img src={picture.data} alt="" draggable={false} />}
        {hidden.map(({ place: at }, i) => (
          <b key={i} className="found" style={place(at)} />
        ))}
        {areas.map((area) => (
          <b key={area.id} className="painted" style={place(area)} />
        ))}
      </span>
    </button>
  );
});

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
  "& img": { position: "absolute", inset: 0, width: "100%", height: "100%", display: "block" },
  "& b": { position: "absolute" },
  // A line of text is about a pixel high here.
  "& .found": { minWidth: 4, minHeight: 3, backgroundColor: "#f09000" },
  "& .painted": { minWidth: 3, minHeight: 3, backgroundColor: "#111" },
} as const;
