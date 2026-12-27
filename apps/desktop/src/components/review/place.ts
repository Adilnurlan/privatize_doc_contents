import type { Box } from "../../review/areas";

/** Where a box, in shares of the page, stands on the page's element. */
export const place = (box: Box) => ({
  left: `${100 * box.x}%`,
  top: `${100 * box.y}%`,
  width: `${100 * box.width}%`,
  height: `${100 * box.height}%`,
});
