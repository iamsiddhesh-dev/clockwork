"use client";

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { shortDay } from "@/lib/when";
import { howMany } from "@/lib/words";
import { useDecisions } from "./decisions";
import { bandStart, BAND_DAYS, dayAt, mainSpot, spotsFor, spread } from "./moments";
import { pageAt } from "./nav";
import { useShell } from "./shell-context";
import { useToasts } from "./toasts";

const TICKS_A_DAY = 8;
/** A narrow window shows one week, so marks keep apart. */
const NARROW = 780;
const NARROW_FROM = 3.5;
/** How near the pointer has to be to a mark to pick it. */
const REACH_PX = 46;

/**
 * The clock across the top of every page: a week behind, now, a week ahead.
 * Marks are this page's; one label at a time says what one of them is, and
 * moves to whichever is pointed at, here or in the list below.
 */
export function Band() {
  const { summary } = useShell();
  return (
    <section className="band" aria-label="Two weeks, with now in the middle">
      {summary && <Rule />}
    </section>
  );
}

function Rule() {
  const pathname = usePathname();
  const router = useRouter();
  const summary = useShell().summary!;
  const { statusOf } = useDecisions();
  const rule = useRef<HTMLDivElement>(null);
  const label = useRef<HTMLDivElement>(null);
  const jump = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [pointed, setPointed] = useState<string | null>(null);

  useLayoutEffect(() => {
    const element = rule.current;
    if (!element) return;
    const measure = () => setWidth(element.clientWidth);
    measure();
    const watching = new ResizeObserver(measure);
    watching.observe(element);
    return () => watching.disconnect();
  }, []);

  const page = pageAt(pathname)?.key ?? "today";
  const about = pathname.split("/")[2] ?? null;
  const now = useMemo(() => new Date(summary.now), [summary.now]);
  const start = useMemo(() => bandStart(now), [now]);
  const nowDay = dayAt(now, start);

  const [from, to] = width >= NARROW ? [0, BAND_DAYS] : [NARROW_FROM, BAND_DAYS - NARROW_FROM];
  const px = (day: number) => Math.round(((day - from) / (to - from)) * (width - 1));

  // A letter just decided on, before the summary has been read again.
  const moments = summary.moments.map((moment) => {
    if (moment.kind !== "letter" && moment.kind !== "sending") return moment;
    const status = statusOf({ id: moment.id, status: moment.kind === "letter" ? "pending" : "held" });
    return { ...moment, kind: status === "pending" ? ("letter" as const) : ("sending" as const) };
  });
  const spots = spread(
    spotsFor(moments, { page, about, start }).filter((s) => s.day >= from && s.day <= to),
    px,
  );
  const hot =
    spots.find((s) => s.moment.id === pointed || (pointed && s.moment.thread_id === pointed)) ??
    mainSpot(spots, nowDay);

  // Keep the label inside the band, whole pixels only.
  const says = hot && `${hot.text}|${hot.day}|${hot.more}`;
  const placed = useRef(false);
  useLayoutEffect(() => {
    const box = label.current;
    const words = box?.firstElementChild as HTMLElement | null;
    if (!box || !words || !hot || !width) return;
    const half = words.offsetWidth / 2;
    const beside = jump.current && jump.current.offsetTop < box.offsetTop;
    const right = width - (beside ? jump.current!.offsetWidth + 16 : 0);
    const x = Math.round(Math.max(half, Math.min(right - half, px(hot.day))));
    if (!placed.current) box.style.transition = "none";
    box.style.transform = `translateX(${x}px)`;
    if (!placed.current) {
      void box.offsetWidth; // take the first place without moving there
      box.style.transition = "";
      placed.current = true;
    }
    // px is worked out from these.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [says, width, from]);

  // A row pointed at in the list moves the label to its mark.
  useEffect(() => {
    let soon: number | undefined;
    function onOver(event: PointerEvent) {
      const target = event.target as Element | null;
      if (!target?.closest || target.closest(".rule")) return;
      const about = target.closest<HTMLElement>("[data-about]")?.dataset.about ?? null;
      window.clearTimeout(soon);
      soon = window.setTimeout(() => setPointed(about), 70);
    }
    document.addEventListener("pointerover", onOver);
    return () => {
      document.removeEventListener("pointerover", onOver);
      window.clearTimeout(soon);
    };
  }, []);

  const lean = useLean(rule);

  function nearest(clientX: number) {
    const x = clientX - rule.current!.getBoundingClientRect().left;
    let best: (typeof spots)[number] | null = null;
    let reach = REACH_PX;
    for (const spot of spots) {
      const away = Math.abs(px(spot.day) - x);
      if (away < reach) [best, reach] = [spot, away];
    }
    return best;
  }

  const ticks = [];
  for (let i = Math.ceil(from * TICKS_A_DAY); i <= to * TICKS_A_DAY; i++) ticks.push(i);
  const dates = [0, 2, 4, 8, 10, 12].filter((day) => day >= from && day <= to);

  return (
    <>
      <div
        ref={rule}
        className="rule"
        data-new="true"
        style={{ cursor: pointed ? "pointer" : undefined }}
        onPointerMove={(event) => {
          lean.toward(event.clientX);
          setPointed(nearest(event.clientX)?.moment.id ?? null);
        }}
        onPointerLeave={() => {
          lean.away();
          setPointed(null);
        }}
        onClick={(event) => {
          const spot = nearest(event.clientX);
          // A mark is a button of its own, for the keyboard.
          if (spot?.href && !(event.target as Element).closest(".moment")) router.push(spot.href);
        }}
      >
        {width > 0 && (
          <>
            {ticks.map((i, n) => (
              <i
                key={i}
                className={i % TICKS_A_DAY ? "tick" : "tick day"}
                style={{ left: px(i / TICKS_A_DAY), "--i": n } as React.CSSProperties}
              />
            ))}
            {dates.map((day, n) => {
              const date = new Date(start.getFullYear(), start.getMonth(), start.getDate() + day);
              const first = n === 0 || date.getDate() <= 2;
              return (
                <div
                  key={day}
                  className={px(day) < 20 ? "date edge" : "date"}
                  style={{ left: px(day) }}
                >
                  {first ? shortDay(date) : date.getDate()}
                </div>
              );
            })}
            <div className="now-line" style={{ left: px(nowDay) }} />
            <div className="date now" style={{ left: px(nowDay) }}>
              Now
            </div>
            {spots.map((spot) => (
              <button
                key={`${spot.moment.kind === "sending" ? "letter" : spot.moment.kind}:${spot.moment.id}`}
                type="button"
                className="moment"
                data-dim={hot !== spot}
                data-moment={spot.moment.id}
                style={{ left: px(spot.day) }}
                aria-label={spot.text}
                onFocus={(event) => {
                  if (event.currentTarget.matches(":focus-visible")) setPointed(spot.moment.id);
                }}
                onBlur={() => setPointed(null)}
                onClick={() => spot.href && router.push(spot.href)}
              >
                <i className={`mark ${spot.mark}`} />
              </button>
            ))}
          </>
        )}
        <div ref={label} className="moment-label" aria-hidden="true">
          {hot && width > 0 && (
            <span key={says}>
              {hot.text}
              <small>
                {hot.day === nowDay
                  ? "now"
                  : shortDay(
                      new Date(start.getFullYear(), start.getMonth(), start.getDate() + Math.floor(hot.day)),
                    )}
                {hot.more > 0 && `, and ${hot.more} more`}
              </small>
            </span>
          )}
        </div>
      </div>
      {summary.demo && <Jump box={jump} />}
    </>
  );
}

/** The ticks lean toward the pointer and settle when it leaves. Written
 *  straight to the page: a render for every pointer move would be waste. */
function useLean(rule: React.RefObject<HTMLDivElement | null>) {
  const state = useRef({ x: 0, toX: 0, by: 0, toBy: 0, frame: 0 });
  useEffect(() => {
    const at = state.current;
    return () => cancelAnimationFrame(at.frame);
  }, []);

  function step() {
    const at = state.current;
    at.x += (at.toX - at.x) * 0.28;
    at.by += (at.toBy - at.by) * 0.16;
    const still = at.toBy === 0 && at.by < 0.01;
    for (const tick of rule.current?.querySelectorAll<HTMLElement>(".tick") ?? []) {
      const away = (parseFloat(tick.style.left) - at.x) / 38;
      tick.style.transform = still
        ? ""
        : `scaleY(${(1 + at.by * Math.exp(-away * away)).toFixed(3)})`;
    }
    at.frame = still ? 0 : requestAnimationFrame(step);
  }

  return {
    toward(clientX: number) {
      if (!rule.current || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
      const at = state.current;
      at.toX = clientX - rule.current.getBoundingClientRect().left;
      if (!at.toBy) at.x = at.toX;
      at.toBy = 0.9;
      if (!at.frame) at.frame = requestAnimationFrame(step);
    },
    away() {
      state.current.toBy = 0;
    },
  };
}

/** How far off the real time the clock has to be to offer going back. */
const MOVED_MS = 60 * 60 * 1000;

/**
 * The demo's own clock: move it on, and whatever comes due happens for real.
 * Every time in the api goes through it, so this is not a trick of the
 * display.
 */
function Jump({ box }: { box: React.RefObject<HTMLDivElement | null> }) {
  const { summary, refreshSummary } = useShell();
  const { show } = useToasts();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [moved, setMoved] = useState(false);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- needs the real time, which a render can't read
    if (summary) setMoved(new Date(summary.now).getTime() - Date.now() > MOVED_MS);
  }, [summary]);

  async function go(days: number | null) {
    setBusy(true);
    try {
      const token = await accessToken();
      if (days === null) {
        await api.resetClock(token);
        show({ id: "clock", mark: "done", text: "Back to the real time", ms: 3500 });
      } else {
        const { fired } = await api.advanceClock(token, days);
        const came =
          fired.length === 0 ? "nothing was due" : `${howMany(fired.length, "check-in").toLowerCase()} came due`;
        show({ id: "clock", mark: "done", text: `${howMany(days, "day")} later, ${came}`, ms: 5000 });
      }
    } catch (err) {
      show({ id: "clock", mark: "bad", text: (err as Error).message, ms: 7000 });
    } finally {
      setBusy(false);
      refreshSummary();
      router.refresh();
    }
  }

  return (
    <div className="jump" ref={box} role="group" aria-label="The demo's clock">
      <span>{busy ? "Moving on" : "Jump ahead"}</span>
      {[3, 7].map((days) => (
        <button key={days} type="button" disabled={busy} onClick={() => go(days)}>
          {days} days
        </button>
      ))}
      {moved && (
        <button type="button" disabled={busy} onClick={() => go(null)}>
          Back to now
        </button>
      )}
    </div>
  );
}

/** Sends the diamond from the button that said yes to its letter's mark on
 *  the clock. */
export function flyToBand(from: Element | null, letterId: string) {
  if (!from || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const mark =
    document.querySelector(`[data-moment="${letterId}"] .mark`) ?? document.querySelector(".now-line");
  if (!mark) return;
  const a = from.getBoundingClientRect();
  const b = mark.getBoundingClientRect();
  if (b.bottom < 0) return;
  const flying = document.createElement("div");
  flying.className = "fly";
  flying.append(document.createElement("i"));
  document.body.append(flying);
  const timing = { duration: 620, fill: "both" } as const;
  flying.animate(
    [{ transform: `translateX(${a.left}px)` }, { transform: `translateX(${b.left}px)` }],
    { ...timing, easing: "cubic-bezier(.5,0,.3,1)" },
  );
  (flying.firstChild as HTMLElement).animate(
    [
      { transform: `translateY(${a.top}px) rotate(45deg)` },
      { transform: `translateY(${b.top}px) rotate(225deg)` },
    ],
    { ...timing, easing: "cubic-bezier(.3,0,.1,1)" },
  ).onfinish = () => {
    flying.remove();
    mark.animate([{ scale: 1.8 }, {}], { duration: 420, easing: "cubic-bezier(.32,.72,0,1)" });
  };
}
