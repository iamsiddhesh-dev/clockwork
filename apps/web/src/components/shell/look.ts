/** Light or dark, decided in <head>, before the browser paints anything. */

export type Look = "light" | "dark";

/** Only ever written when someone picks one, so the default can change. */
const LOOK_KEY = "cw-look";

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

/** A string because it has to run ahead of React. */
export const BEFORE_PAINT = `
try {
  if (localStorage.getItem('${LOOK_KEY}') === 'dark') {
    document.documentElement.dataset.theme = 'dark';
  }
} catch (e) {}
`.trim();
