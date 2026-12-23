/**
 * Which way a page arrives: from the right when going into something or on to
 * the next, from the left when coming back out of it.
 */

export type Way = "in" | "out" | "";

let stepBack = false;

/** Said by the "previous" link just before it is followed. */
export function goingBack() {
  stepBack = true;
}

export function wayBetween(from: string, to: string): Way {
  const back = stepBack;
  stepBack = false;
  const a = from.split("/").filter(Boolean);
  const b = to.split("/").filter(Boolean);
  if (a[0] !== b[0] || from === to) return "";
  if (a.length === b.length) return back ? "out" : "in";
  return b.length > a.length ? "in" : "out";
}
