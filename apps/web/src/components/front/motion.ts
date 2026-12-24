/** What everything that moves on the front page shares: one curve, one frame
 *  loop that rests while nothing is on screen, and no motion for whoever asked
 *  for none. */

export const CURVE = "cubic-bezier(.32,.72,0,1)";

export const between = (value: number, low: number, high: number) =>
  Math.min(high, Math.max(low, value));

/** 0 to 1 with no speed and no jerk at either end. */
export function glide(k: number): number {
  if (k <= 0) return 0;
  if (k >= 1) return 1;
  return k * k * k * (k * (k * 6 - 15) + 10);
}

export const isCalm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Tells `changed` when an element comes on screen and when it leaves.
 *  Returns what stops it, as an effect needs. */
export function watch(element: Element, changed: (on: boolean) => void, amount = 0, margin = "0px") {
  const observer = new IntersectionObserver(
    (entries) => changed(entries[entries.length - 1].isIntersecting),
    { threshold: amount, rootMargin: margin },
  );
  observer.observe(element);
  return () => observer.disconnect();
}

type Drawn = { element: Element; draw: (seconds: number) => void; on: boolean };
const drawn = new Set<Drawn>();
let frame = 0;
let last = 0;

function loop(ms: number) {
  // A slow frame moves things late, never far.
  const seconds = between((ms - last) / 1000, 0, 0.05);
  last = ms;
  let any = false;
  for (const one of drawn) {
    // A page being left is taken away a moment before its effects are.
    if (!one.on || !one.element.isConnected) continue;
    any = true;
    one.draw(seconds);
  }
  frame = any ? requestAnimationFrame(loop) : 0;
}

/** Draws every frame, only while the element is on screen. */
export function whileSeen(element: Element, draw: (seconds: number) => void) {
  const one: Drawn = { element, draw, on: false };
  drawn.add(one);
  const stop = watch(
    element,
    (on) => {
      one.on = on;
      if (!on || frame) return;
      last = performance.now();
      frame = requestAnimationFrame(loop);
    },
    0,
    "60px",
  );
  return () => {
    stop();
    drawn.delete(one);
  };
}

/** Lays something out before its first paint, and again when its box changes. */
export function onResize(element: Element, layOut: () => void) {
  const observer = new ResizeObserver(layOut);
  observer.observe(element);
  return () => observer.disconnect();
}
