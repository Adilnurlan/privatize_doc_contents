// Areas of pages painted over by hand: drawing, moving and resizing them, kept apart from
// the components (and tested with `npm test`). Positions are shares (0 to 1) of the page
// as shown.
import type { DetectedEntity, PageArea, Place } from "../api/types.ts";

export interface Point {
  x: number;
  y: number;
}

export interface Box extends Point {
  width: number;
  height: number;
}

/** The corners an area is resized by: north-west and so on. */
export const CORNERS = ["nw", "ne", "sw", "se"] as const;
export type Corner = (typeof CORNERS)[number];

/** A smaller drag was a click, or a slip of the hand. */
const LEAST = 0.006;

const within = (value: number, least: number, most: number) =>
  Math.max(least, Math.min(most, value));

/** Where the pointer is on a page whose box on screen is `rect`. */
export function pointOn(rect: { left: number; top: number; width: number; height: number }, x: number, y: number): Point {
  return {
    x: within((x - rect.left) / rect.width, 0, 1),
    y: within((y - rect.top) / rect.height, 0, 1),
  };
}

/** The box between two points. */
export function between(a: Point, b: Point): Box {
  const [x, y] = [Math.min(a.x, b.x), Math.min(a.y, b.y)];
  return { x, y, width: Math.max(a.x, b.x) - x, height: Math.max(a.y, b.y) - y };
}

export function bigEnough(box: Box): boolean {
  return box.width >= LEAST && box.height >= LEAST;
}

/** The box moved, but never off the page. */
export function moved<T extends Box>(box: T, dx: number, dy: number): T {
  return {
    ...box,
    x: within(box.x + dx, 0, 1 - box.width),
    y: within(box.y + dy, 0, 1 - box.height),
  };
}

/** The box with one corner taken to `to`; the opposite corner stays, and the box keeps
 * the least size. */
export function resized<T extends Box>(box: T, corner: Corner, to: Point): T {
  let [left, top, right, bottom] = [box.x, box.y, box.x + box.width, box.y + box.height];
  if (corner.endsWith("w")) left = Math.min(to.x, right - LEAST);
  else right = Math.max(to.x, left + LEAST);
  if (corner.startsWith("n")) top = Math.min(to.y, bottom - LEAST);
  else bottom = Math.max(to.y, top + LEAST);
  return { ...box, x: left, y: top, width: right - left, height: bottom - top };
}

export const onPage = (area: PageArea, page: number) => area.page === null || area.page === page;

export function replaced(areas: readonly PageArea[], next: PageArea): PageArea[] {
  return areas.map((a) => (a.id === next.id ? next : a));
}

/** A detection's line on a page. */
export interface Mark {
  entity: DetectedEntity;
  place: Place;
}

/** What to highlight, by page. */
export function marksByPage(
  entities: readonly DetectedEntity[],
  places: Readonly<Record<string, Place[]>>,
): Map<number, Mark[]> {
  const pages = new Map<number, Mark[]>();
  for (const entity of entities) {
    for (const place of places[entity.id] ?? []) {
      const list = pages.get(place.page);
      if (list === undefined) pages.set(place.page, [{ entity, place }]);
      else list.push({ entity, place });
    }
  }
  return pages;
}

const STEP = 400;

/** The width in pixels to ask a page's picture in: sharp on this screen, in steps, so that
 * a window being resized does not ask for each width. */
export function pictureWidth(shown: number, density: number): number {
  return within(Math.ceil((shown * density) / STEP) * STEP, STEP, 2800);
}
