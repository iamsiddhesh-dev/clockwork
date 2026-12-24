"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { between, glide, isCalm, whileSeen, watch } from "./motion";
import { Words } from "./words";

type Day = {
  /** Days after January 5. */
  day: number;
  date: string;
  label: string;
  title: string;
  say: string;
  letter: { kind: string; to: string; text: string[]; mark: "done" | "you"; foot: string };
};

const DAYS = 27;
const WAITS = { mark: "you", foot: "Waits for your yes" } as const;
const MOMENTS: Day[] = [
  {
    day: 0,
    date: "Tuesday, January 5",
    label: "Pitch sent",
    title: "You approve a pitch to Nordlys",
    say: "It goes out, and a check is set for Saturday. Four days is the wait after a pitch, five after a quote.",
    letter: {
      kind: "Pitch",
      to: "To Nordlys",
      text: [
        "Hi,",
        "You need a React engineer for the payments team until June. I rebuilt a checkout and its retry logic last autumn, and I have about 25 hours a week from Monday.",
      ],
      mark: "done",
      foot: "Sent",
    },
  },
  {
    day: 4,
    date: "Saturday, January 9",
    label: "No answer",
    title: "Nordlys has gone quiet",
    say: "A short nudge is written, and waits for you. Had they answered, there would be nothing here.",
    letter: {
      kind: "Nudge",
      to: "To Nordlys",
      text: ["Hi,", "Following up on my note from Tuesday. I still have room this month. Is the role open?"],
      ...WAITS,
    },
  },
  {
    day: 8,
    date: "Wednesday, January 13",
    label: "One day late",
    title: "Jonas’s invoice was due yesterday",
    say: "The first reminder is light, and takes it that the invoice was missed.",
    letter: {
      kind: "Reminder 1",
      to: "INV-0004",
      text: [
        "Hi Jonas,",
        "INV-0004 for $3,200 was due yesterday. It may simply have slipped past. Shall I send it again?",
      ],
      ...WAITS,
    },
  },
  {
    day: 15,
    date: "Wednesday, January 20",
    label: "8 days late",
    title: "A week later, still nothing",
    say: "The second says plainly that it is late, and asks for a date.",
    letter: {
      kind: "Reminder 2",
      to: "INV-0004",
      text: ["Hi Jonas,", "INV-0004 for $3,200 is now 8 days overdue. Which day will it be paid?"],
      ...WAITS,
    },
  },
  {
    day: 22,
    date: "Wednesday, January 27",
    label: "15 days late",
    title: "The third one is direct",
    say: "Each is firmer than the last. None of them goes without your yes.",
    letter: {
      kind: "Reminder 3",
      to: "INV-0004",
      text: [
        "Hi Jonas,",
        "INV-0004 for $3,200 is 15 days overdue, and this is my third note. I am holding further work until it is settled.",
      ],
      ...WAITS,
    },
  },
  {
    day: 24,
    date: "Friday, January 29",
    label: "Paid",
    title: "Jonas pays, and you mark it paid",
    say: "The reminders stop there. Nothing else for you to remember.",
    letter: {
      kind: "Invoice",
      to: "INV-0004",
      text: ["$3,200, paid on January 29."],
      mark: "done",
      foot: "Paid",
    },
  },
];
const LAST = MOMENTS.length - 1;
const DWELL = 3.6;

const share = (day: number) => `${(day / DAYS) * 100}%`;
/** The moment a day belongs to: the latest one that has come. */
const momentAt = (day: number) => Math.max(0, MOMENTS.findLastIndex((moment) => moment.day <= day + 0.3));
const nearest = (day: number) =>
  MOMENTS.reduce((best, one, i) => (Math.abs(one.day - day) < Math.abs(MOMENTS[best].day - day) ? i : best), 0);

const TICKS = Array.from({ length: DAYS * 4 + 1 }, (_, i) => i);
const DATES = [0, 4, 8, 12, 16, 20, 24];

/** Four weeks on the app's own clock, to drag along or to watch. */
export function Month() {
  const band = useRef<HTMLDivElement>(null);
  const rule = useRef<HTMLDivElement>(null);
  const now = useRef<HTMLDivElement>(null);
  const label = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState(0);
  const move = useRef<{ to: (i: number) => void; drag: (x: number | null) => void }>({
    to: () => {},
    drag: () => {},
  });

  useEffect(() => {
    const element = band.current!;
    const calm = isCalm();
    let day = 0;
    let from = 0;
    let to = 0;
    let gone = 1;
    let rested = 0;
    let shown = 0;
    let dragged: number | null = null;
    let taken = calm;
    let seen = false;

    function place() {
      now.current!.style.transform = `translateX(${(day / DAYS) * 100}%)`;
      const next = momentAt(day);
      if (next !== shown) setAt((shown = next));
    }
    function goTo(i: number) {
      to = MOMENTS[between(i, 0, LAST)].day;
      from = day;
      gone = 0;
      rested = 0;
      if (!calm) return;
      day = to;
      gone = 1;
      place();
    }

    move.current = {
      to: (by) => {
        taken = true;
        goTo(nearest(to) + by);
      },
      drag: (x) => {
        taken = true;
        if (x === null) {
          if (dragged !== null) goTo(nearest(dragged));
          dragged = null;
          return;
        }
        const box = rule.current!.getBoundingClientRect();
        dragged = between(((x - box.left) / box.width) * DAYS, 0, DAYS);
      },
    };

    const stopWatching = watch(element, (on) => (seen = on), 0.6);
    const stopDrawing = whileSeen(element, (seconds) => {
      if (dragged !== null) {
        day += (dragged - day) * (calm ? 1 : 1 - Math.exp(-seconds * 18));
        place();
      } else if (gone < 1) {
        gone = Math.min(1, gone + seconds / (0.75 + Math.abs(to - from) * 0.07));
        day = from + (to - from) * glide(gone);
        place();
      } else if (!taken && seen && (rested += seconds) > DWELL) {
        goTo(shown === LAST ? 0 : shown + 1);
      }
    });
    return () => {
      stopWatching();
      stopDrawing();
    };
  }, []);

  // The label stands over its mark, but never past the ruler's ends.
  useLayoutEffect(() => {
    const box = label.current!;
    const place = () => {
      const width = rule.current!.clientWidth;
      const words = (box.firstElementChild as HTMLElement).offsetWidth;
      const x = (MOMENTS[at].day / DAYS) * width - words / 2;
      box.style.transform = `translateX(${Math.round(between(x, 0, width - words))}px)`;
    };
    place();
    const watching = new ResizeObserver(place);
    watching.observe(rule.current!);
    return () => watching.disconnect();
  }, [at]);

  const moment = MOMENTS[at];
  const { letter } = moment;
  return (
    <>
      <div
        ref={band}
        className="f-month"
        role="slider"
        tabIndex={0}
        aria-label="Day of the month"
        aria-valuemin={0}
        aria-valuemax={LAST}
        aria-valuenow={at}
        aria-valuetext={`${moment.date}: ${moment.title}`}
        onPointerDown={(event) => {
          if (event.button) return;
          event.currentTarget.setPointerCapture(event.pointerId);
          move.current.drag(event.clientX);
        }}
        onPointerMove={(event) => {
          if (event.currentTarget.hasPointerCapture(event.pointerId)) move.current.drag(event.clientX);
        }}
        onLostPointerCapture={() => move.current.drag(null)}
        onKeyDown={(event) => {
          const by = { ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1 }[event.key];
          if (!by) return;
          event.preventDefault();
          move.current.to(by);
        }}
      >
        <div className="f-wrap">
          <div className="f-rule" ref={rule}>
            {TICKS.map((i) => (
              <i
                key={i}
                className={i % 4 ? (i % 2 ? "f-t f-fine" : "f-t") : "f-t f-day"}
                style={{ left: share(i / 4) }}
              />
            ))}
            {DATES.map((day) => (
              <span key={day} className={day % 8 ? "f-date f-fine" : day ? "f-date" : "f-date f-edge"} style={{ left: share(day) }}>
                {day ? 5 + day : "Jan 5"}
              </span>
            ))}
            {MOMENTS.map(({ day }, i) => (
              <span
                key={day}
                className="f-moment"
                data-at={i === at ? "now" : i < at ? "past" : undefined}
                style={{ left: share(day) }}
              >
                <i />
              </span>
            ))}
            <div className="f-now" ref={now}>
              <b />
            </div>
            <div className="f-label" ref={label}>
              <span key={at}>{moment.label}</span>
            </div>
          </div>
        </div>
      </div>
      <div className="f-wrap">
        <div className="f-on-day">
          <div key={at} className={at ? "f-came" : undefined}>
            <p className="f-date-of">{moment.date}</p>
            <h3 className="f-h3">{moment.title}</h3>
            <p className="f-tell">{moment.say}</p>
          </div>
          <article className="letter" aria-label="The letter of that day">
            <div className="letter-to">
              <h3>{letter.kind}</h3>
              <span>{letter.to}</span>
            </div>
            <div className="letter-text" key={at}>
              <Words text={letter.text} />
            </div>
            <div className="letter-foot">
              <i className={`mark ${letter.mark}`} />
              <span>{letter.foot}</span>
            </div>
          </article>
        </div>
      </div>
    </>
  );
}
