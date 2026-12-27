import assert from "node:assert/strict";
import { test } from "node:test";

import type { DetectedEntity, PageArea } from "../api/types.ts";
import { between, bigEnough, marksByPage, moved, onPage, pictureWidth, pointOn, replaced, resized } from "./areas.ts";

const area = (over: Partial<PageArea> = {}): PageArea => ({
  id: "a", page: 1, x: 0.2, y: 0.3, width: 0.4, height: 0.1, ...over,
});
const near = (a: number, b: number) => assert.ok(Math.abs(a - b) < 1e-9, `${a} is not ${b}`);

test("a drag in any direction makes the same box, and ends at the page's edge", () => {
  const rect = { left: 100, top: 50, width: 200, height: 400 };
  assert.deepEqual(pointOn(rect, 150, 150), { x: 0.25, y: 0.25 });
  assert.deepEqual(pointOn(rect, 10, 900), { x: 0, y: 1 });
  const box = between({ x: 0.5, y: 0.75 }, { x: 0.25, y: 0.25 });
  assert.deepEqual(box, { x: 0.25, y: 0.25, width: 0.25, height: 0.5 });
  assert.deepEqual(between({ x: 0.25, y: 0.25 }, { x: 0.5, y: 0.75 }), box);
  assert.ok(bigEnough(box));
  assert.ok(!bigEnough({ ...box, height: 0.001 }));
});

test("an area is never moved off the page", () => {
  const right = moved(area(), 0.9, 0.9);
  near(right.x + right.width, 1);
  near(right.y + right.height, 1);
  const left = moved(area(), -0.9, -0.9);
  assert.deepEqual([left.x, left.y, left.width, left.height], [0, 0, 0.4, 0.1]);
});

test("a corner follows the pointer, the opposite one stays", () => {
  const nw = resized(area(), "nw", { x: 0.1, y: 0.1 });
  near(nw.x, 0.1);
  near(nw.x + nw.width, 0.6);
  near(nw.y + nw.height, 0.4);
  const se = resized(area(), "se", { x: 0.9, y: 0.35 });
  assert.deepEqual([se.x, se.y], [0.2, 0.3]);
  near(se.width, 0.7);
  // Past the opposite corner it stops, a little box still.
  const crossed = resized(area(), "se", { x: 0, y: 0 });
  assert.ok(crossed.width > 0 && crossed.height > 0);
  assert.deepEqual([crossed.x, crossed.y], [0.2, 0.3]);
});

test("an area without a page is on every page", () => {
  assert.ok(onPage(area({ page: null }), 7));
  assert.ok(!onPage(area(), 7));
  assert.deepEqual(replaced([area(), area({ id: "b" })], area({ page: null })).map((a) => a.page), [null, 1]);
});

test("a value over two lines has two marks; one outside the pages has none", () => {
  const entity = (id: string) => ({ id }) as DetectedEntity;
  const place = (page: number, y: number) => ({ page, x: 0, y, width: 1, height: 0.1 });
  const marks = marksByPage([entity("a"), entity("b"), entity("c")], {
    a: [place(1, 0.1), place(1, 0.2)],
    b: [],
    c: [place(3, 0.5)],
  });
  assert.deepEqual([...marks].map(([page, list]) => [page, list.map((m) => m.entity.id)]), [
    [1, ["a", "a"]],
    [3, ["c"]],
  ]);
});

test("pictures are asked for in steps, within what the engine draws", () => {
  assert.equal(pictureWidth(800, 2), 1600);
  assert.equal(pictureWidth(801, 2), 2000);
  assert.equal(pictureWidth(20, 1), 400);
  assert.equal(pictureWidth(5000, 2), 2800);
});
