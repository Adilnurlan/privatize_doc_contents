import { type RefObject, useCallback, useEffect, useRef, useState } from "react";

/** Whether the element is on screen, or about to be, for more than a moment.
 * `scroller` is the selector of what scrolls it, `margin` how far off counts as near. */
export function useNear(
  element: RefObject<HTMLElement | null>,
  scroller: string,
  margin: string,
): boolean {
  const [near, setNear] = useState(false);
  const timer = useRef<number | undefined>(undefined);
  const watch = useCallback(() => {
    const observer = new IntersectionObserver(
      ([entry]) => {
        window.clearTimeout(timer.current);
        const next = entry.isIntersecting;
        // Pages a quick scroll flies past are not drawn.
        timer.current = window.setTimeout(() => setNear(next), next ? 120 : 1000);
      },
      { root: element.current!.closest(scroller), rootMargin: margin },
    );
    observer.observe(element.current!);
    return () => {
      observer.disconnect();
      window.clearTimeout(timer.current);
    };
  }, [element, scroller, margin]);
  useEffect(watch, [watch]);
  return near;
}
