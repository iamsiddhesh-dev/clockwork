/**
 * Light or dark, and the intro on a first visit: both decided in <head>,
 * before the browser paints anything.
 */

export type Look = "light" | "dark";

/** Only ever written when someone picks one, so the default can change. */
const LOOK_KEY = "cw-look";
const PRELOAD_KEY = "cw-preloaded";

export function readLook(): Look {
  return document.documentElement.dataset.theme === "dark" ? "dark" : "light";
}

export function applyLook(look: Look) {
  document.documentElement.dataset.theme = look;
  try {
    window.localStorage.setItem(LOOK_KEY, look);
  } catch {
    /* storage throws outright in some private windows: it won't be kept */
  }
  window.dispatchEvent(new Event(LOOK_KEY));
}

export function watchLook(changed: () => void): () => void {
  window.addEventListener(LOOK_KEY, changed);
  return () => window.removeEventListener(LOOK_KEY, changed);
}

/** A string because it has to run ahead of React. `data-preload` lets CSS
 *  show and lift the intro with no JavaScript timing involved. */
export const BEFORE_PAINT = `
try {
  if (localStorage.getItem('${LOOK_KEY}') === 'dark') {
    document.documentElement.dataset.theme = 'dark';
  }
  // Only the first time this browser arrives at onboarding, which is the
  // one page that renders the intro.
  if (
    location.pathname.indexOf('/onboarding') === 0 &&
    localStorage.getItem('${PRELOAD_KEY}') !== '1' &&
    !matchMedia('(prefers-reduced-motion: reduce)').matches
  ) {
    document.documentElement.dataset.preload = 'on';
    localStorage.setItem('${PRELOAD_KEY}', '1');
  }
} catch (e) {}
`.trim();
