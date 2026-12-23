/**
 * Dates as the lists say them: a time today, a day otherwise. Always against
 * the workspace's own clock, which the demo can move.
 */

const LOCALE = "en-US";
const DAY_MS = 86_400_000;

/** The server only knows UTC; the browser passes nothing and gets its own. */
type Zone = string | undefined;

/** The calendar day a moment falls on, as a number of days. */
function dayOf(date: Date, timeZone: Zone): number {
  const [y, m, d] = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  })
    .format(date)
    .split("-")
    .map(Number);
  return Date.UTC(y, m - 1, d) / DAY_MS;
}

export function shortDay(date: Date, timeZone?: Zone): string {
  return date.toLocaleDateString(LOCALE, { month: "short", day: "numeric", timeZone });
}

export function clockTime(date: Date, timeZone?: Zone): string {
  return date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone });
}

export function whenText(iso: string, now: string, timeZone?: Zone): string {
  const date = new Date(iso);
  const today = new Date(now);
  const away = dayOf(date, timeZone) - dayOf(today, timeZone);
  if (away === 0) return clockTime(date, timeZone);
  if (away === 1) return "Tomorrow";
  if (away === -1) return "Yesterday";
  if (Math.abs(away) > 300) {
    return date.toLocaleDateString(LOCALE, { month: "short", year: "numeric", timeZone });
  }
  return shortDay(date, timeZone);
}

/** Whole days past a date, at least one. */
export function daysLate(due: string, now: string): number {
  return Math.max(1, Math.floor((new Date(now).getTime() - new Date(due).getTime()) / DAY_MS));
}
