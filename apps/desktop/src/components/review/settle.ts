const settling = new WeakMap<HTMLElement, () => void>();

/**
 * Scrolls by `put`, and again while what is near the new place is being drawn: its height
 * was only guessed until then (see Lazy), so the place asked for would move away.
 */
export function settle(box: HTMLElement, put: () => void): () => void {
  settling.get(box)?.();
  let [frame, frames, still, top, height] = [0, 0, 0, NaN, NaN];
  const stop = () => {
    cancelAnimationFrame(frame);
    box.removeEventListener("wheel", stop);
  };
  const step = () => {
    put();
    still = box.scrollTop === top && box.scrollHeight === height ? still + 1 : 0;
    [top, height] = [box.scrollTop, box.scrollHeight];
    frames += 1;
    if (still < 8 && frames < 60) frame = requestAnimationFrame(step);
    else stop();
  };
  settling.set(box, stop);
  box.addEventListener("wheel", stop, { passive: true }); // the person scrolls on
  step();
  return stop;
}
