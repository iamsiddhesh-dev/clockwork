/**
 * What the clock band shows: which marks belong on a page, where they go and
 * what each one says. No drawing here (band.tsx).
 */

import type { Moment } from "@/lib/api";
import { cleanText } from "@/lib/humanize";
import { addressee, firstName, letterKind } from "@/lib/words";
import type { PageKey } from "./nav";

export type Spot = {
  moment: Moment;
  mark: "you" | "held" | "done" | "next";
  /** Days from the start of the band, on a tick. */
  day: number;
  text: string;
  href: string | null;
};

/** Ticks are three hours apart. */
const TICKS_A_DAY = 8;
/** Two weeks, with today the seventh day. */
export const BAND_DAYS = 14;
const DAYS_BEFORE = 6;
/** Closer than this, two marks would touch. */
const APART_PX = 14;

/** What matters more is the one that stays when two would touch. */
const RANK: Record<Moment["kind"], number> = {
  letter: 0,
  sending: 1,
  received: 2,
  next: 3,
  sent: 4,
  scored: 5,
};

const SHOWN: Record<PageKey, Moment["kind"][]> = {
  today: ["letter", "sending", "received", "next"],
  approvals: ["letter", "sending", "sent"],
  clients: ["letter", "sending", "received", "sent", "next"],
  leads: ["scored", "letter", "sending", "sent"],
  money: ["letter", "sending", "sent", "next"],
  activity: ["scored", "sending", "sent", "next"],
  settings: ["next"],
};

const MONEY = ["send_quote", "send_invoice", "send_payment_chase", "quote_chase", "invoice_chase"];

/** Midnight at the start of the band, in the reader's time zone. */
export function bandStart(now: Date): Date {
  return new Date(now.getFullYear(), now.getMonth(), now.getDate() - DAYS_BEFORE);
}

/** Which day of the band a moment is on, and how far into it. Counted by
 *  calendar day, so a clock change doesn't push the rest along. */
export function dayAt(at: Date, start: Date): number {
  const midnight = new Date(at.getFullYear(), at.getMonth(), at.getDate());
  const whole = Math.round((midnight.getTime() - start.getTime()) / 86_400_000);
  const hours = at.getHours() + at.getMinutes() / 60;
  // Late in the evening it stays on the day's last tick, not the next day's.
  return whole + Math.min(Math.round((hours / 24) * TICKS_A_DAY), TICKS_A_DAY - 1) / TICKS_A_DAY;
}

function belongs(moment: Moment, page: PageKey): boolean {
  if (!SHOWN[page].includes(moment.kind)) return false;
  if (page === "money") return MONEY.includes(moment.action ?? "");
  // A pitch is to a lead, who is nobody's client yet.
  if (page === "clients") return moment.thread_id !== null;
  if (page === "leads") return moment.kind === "scored" || moment.action === "send_pitch";
  return true;
}

function textOf(moment: Moment): string {
  const to = addressee(moment.action, moment.name);
  const kind = letterKind(moment.action);
  switch (moment.kind) {
    case "received":
      return `${firstName(moment.name)} wrote`;
    case "letter":
      return `${kind} for ${to}`;
    case "sending":
      return `${kind} for ${to}, approved`;
    case "sent":
      return `${kind} to ${to}`;
    case "scored":
      return cleanText(moment.text).split(/[.:,]/)[0] || "Scored leads";
    case "next":
      if (moment.action === "invoice_chase") return `Check if ${firstName(moment.name)} paid`;
      return `Check in with ${firstName(moment.name)}`;
  }
}

function hrefOf(moment: Moment, page: PageKey): string | null {
  if (["letter", "sending", "sent"].includes(moment.kind)) {
    return `${page === "today" ? "/today" : "/approvals"}/${moment.id}`;
  }
  if (moment.kind === "scored") return "/leads";
  return moment.thread_id ? `/clients/${moment.thread_id}` : null;
}

const MARKS: Record<Moment["kind"], Spot["mark"]> = {
  letter: "you",
  sending: "held",
  received: "done",
  sent: "done",
  scored: "done",
  next: "next",
};

/**
 * The marks for one page. On the page of one letter or client (`about`: the
 * last part of its address), only that one's, if it has any.
 */
export function spotsFor(
  moments: Moment[],
  { page, about, start }: { page: PageKey; about: string | null; start: Date },
): Spot[] {
  const it = about && moments.find((m) => m.id === about || m.thread_id === about);
  const its = it ? moments.filter((m) => m.id === it.id || (it.thread_id && m.thread_id === it.thread_id)) : [];
  const chosen = its.length > 0 ? its : moments.filter((m) => belongs(m, page));
  return chosen
    .map((moment) => ({
      moment,
      mark: MARKS[moment.kind],
      day: dayAt(new Date(moment.at), start),
      text: textOf(moment),
      href: hrefOf(moment, page),
    }))
    .filter((spot) => spot.day >= 0 && spot.day <= BAND_DAYS)
    .sort((a, b) => RANK[a.moment.kind] - RANK[b.moment.kind] || b.day - a.day);
}

/** Leaves out marks that would touch a more important one, which then says
 *  how many it stands for. `spots` come most important first. */
export function spread(spots: Spot[], px: (day: number) => number): (Spot & { more: number })[] {
  const kept: (Spot & { more: number })[] = [];
  for (const spot of spots) {
    const near = kept.find((k) => Math.abs(px(k.day) - px(spot.day)) < APART_PX);
    if (near) near.more += 1;
    else kept.push({ ...spot, more: 0 });
  }
  return kept;
}

/** The one the label belongs to when nothing is pointed at: your move, then
 *  what is on its way, then what is next, then the latest. */
export function mainSpot<T extends Spot>(spots: T[], nowDay: number): T | null {
  const byDay = [...spots].sort((a, b) => a.day - b.day);
  return (
    byDay.find((s) => s.mark === "you") ??
    byDay.find((s) => s.mark === "held") ??
    byDay.find((s) => s.day > nowDay) ??
    byDay.at(-1) ??
    null
  );
}
