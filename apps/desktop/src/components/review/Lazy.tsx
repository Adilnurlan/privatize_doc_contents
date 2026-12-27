import { type ReactNode, type RefObject, useEffect, useLayoutEffect, useRef, useState } from "react";

interface Props {
  scroller: RefObject<HTMLElement | null>;
  /** About how high it will be, until it has been drawn once. */
  height: number;
  /** Drawn even when it is far from the view. */
  drawn: boolean;
  children: () => ReactNode;
}

/** A part of a long document, drawn only near the view; its room is kept meanwhile. */
export function Lazy({ scroller, height, drawn, children }: Props) {
  const element = useRef<HTMLDivElement>(null);
  const known = useRef(height);
  const [near, setNear] = useState(false);
  const shown = near || drawn;

  useEffect(() => {
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (!entry.isIntersecting && element.current !== null) known.current = element.current.offsetHeight;
        setNear(entry.isIntersecting);
      },
      { root: scroller.current, rootMargin: "800px 0px" },
    );
    observer.observe(element.current!);
    return () => observer.disconnect();
  }, [scroller]);

  // Above the view it moves everything below by what the guess was wrong.
  useLayoutEffect(() => {
    const [own, box] = [element.current!, scroller.current];
    if (!shown || box === null) return;
    const wrong = own.offsetHeight - known.current;
    // The headings that stay above the text cover this much of it.
    const top = box.getBoundingClientRect().top + (parseFloat(getComputedStyle(box).scrollPaddingTop) || 0);
    if (wrong !== 0 && own.getBoundingClientRect().top + known.current <= top) {
      box.scrollTop += wrong;
    }
    known.current = own.offsetHeight;
  }, [shown, scroller]);

  return (
    <div ref={element} data-drawn={shown} style={shown ? undefined : { height: known.current }}>
      {shown && children()}
    </div>
  );
}
