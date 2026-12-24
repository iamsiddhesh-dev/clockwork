"use client";

import { useEffect, useRef, useState } from "react";
import { between, glide, isCalm, onResize, whileSeen } from "./motion";
import { fitMovement, fontFor, layTrain, spring, type Look, type Train } from "./wheels";

const JOBS = [
  { who: "Priya Shah", what: "Quote, Stripe subscription billing migration", sum: "$11,400" },
  { who: "Morgan Lee", what: "Reminder 3, billing audit and dunning rebuild", sum: "$4,750" },
  { who: "Nordlys", what: "Pitch, contract React engineer, payments team", sum: "74 fit" },
  { who: "Jonas Berg", what: "Invoice, checkout rebuild and retry logic", sum: "$7,410" },
];
const STATIONS = [
  { name: "Notices", says: "noticed" },
  { name: "Writes", says: "being written" },
  { name: "You say yes", says: "waits for you" },
  { name: "Sends", says: "sent" },
  { name: "Follows up", says: "will be followed up" },
];
const LOOKS: Look[] = ["line", "line", "you", "solid", "solid"];
const YOU = 2;

/** One yes, in seconds, and how long it waits before it shows one by itself:
 *  at first, and once a visitor has pressed. */
const RUN = 5.4;
const WAIT = 2.8;
const WAIT_USED = 9;
/** How many teeth go by for one yes. */
const TEETH = 60;

const markAt = (i: number, at: number) =>
  i === YOU && at === YOU ? "you" : i < at || (i === at && at > YOU) ? "done" : "next";

/** Five wheels in mesh. Two notice and write, the third is the visitor, and
 *  nothing after it turns without a yes. */
export function Movement() {
  const works = useRef<HTMLDivElement>(null);
  const train = useRef<HTMLDivElement>(null);
  const yes = useRef<HTMLButtonElement>(null);
  const hair = useRef<SVGSVGElement>(null);
  const runner = useRef<HTMLElement>(null);
  const press = useRef<() => void>(() => {});
  const [turns, setTurns] = useState(0);
  const [at, setAt] = useState(YOU);
  const [waiting, setWaiting] = useState(true);

  useEffect(() => {
    const box = works.current!;
    const calm = isCalm();
    let wheels: Train | null = null;
    let width = 0;
    let apart = 0;
    let unit = 0;
    // Finished yeses, and how far through the one under way: null when resting.
    let moves = 0;
    let under: number | null = null;
    let swapped = false;
    let rested = 0;
    let used = false;
    let station = YOU;

    /* A letter goes out to the right as the next one comes in from the left. */
    function place() {
      if (!wheels) return;
      const k = under === null ? 0 : glide(under);
      const span = apart * 5;
      const gone = k * span;
      const x = width / 2 + (gone <= span / 2 ? gone : gone - span);
      wheels.turn((moves + k) * TEETH * Math.PI * unit);
      runner.current!.style.transform = `translate(${x}px, -50%) rotate(${45 + k * 360}deg)`;
      if (under === null) return;
      if (!swapped && gone > span / 2) {
        swapped = true;
        setTurns((n) => n + 1);
      }
      const next = between(Math.floor((x - width / 2) / apart + 2.5), 0, 4);
      if (next !== station && !(next === YOU && swapped)) setAt((station = next));
    }

    function layOut() {
      const height = box.clientHeight;
      width = box.clientWidth;
      if (!width || !height) return;
      // On a phone the middle three; otherwise the outer wheels end on the
      // page's margins and the inner two take what height there is.
      apart = width < 700 ? width * 0.4 : width / 5;
      unit = apart / 64;
      const set = fitMovement(apart, unit, height);
      wheels = layTrain(
        train.current!,
        set.teeth.map((teeth, i) => ({
          teeth,
          look: LOOKS[i],
          to: i < 4 ? Math.atan2(set.y[i + 1] - set.y[i], apart) : 0,
        })),
        unit,
        width / 2 - 2 * apart,
        height - set.foot,
      );
      for (const wheel of wheels.wheels) {
        const top = wheel.y + wheel.r + unit + 7;
        const lead = document.createElement("i");
        lead.className = "f-lead";
        lead.style.cssText = `left:${Math.round(wheel.x)}px;top:${top}px;height:${Math.max(0, height + 14 - top)}px`;
        train.current!.append(lead);
      }

      const you = wheels.wheels[YOU];
      const size = Math.round(you.r * 0.9);
      const button = yes.current!.style;
      const coil = hair.current!;
      button.left = coil.style.left = `${you.x}px`;
      button.top = coil.style.top = `${you.y}px`;
      button.width = button.height = `${size}px`;
      button.fontSize = fontFor(size, 0.29, 17, 34);
      coil.setAttribute("viewBox", `${-you.r} ${-you.r} ${you.r * 2} ${you.r * 2}`);
      coil.style.width = coil.style.height = `${you.r * 2}px`;
      coil.style.margin = `${-you.r}px 0 0 ${-you.r}px`;
      coil.firstElementChild!.setAttribute("d", spring(size / 2 + 5, you.r * 0.75));
      place();
    }

    function start() {
      if (under !== null) return;
      rested = 0;
      if (calm) {
        setTurns((n) => n + 1);
        return;
      }
      under = 0;
      swapped = false;
      setWaiting(false);
    }
    press.current = () => {
      used = true;
      start();
    };

    const stopSizing = onResize(box, layOut);
    const stopDrawing = calm
      ? undefined
      : whileSeen(box, (seconds) => {
          if (under === null) {
            rested += seconds;
            if (rested > (used ? WAIT_USED : WAIT)) start();
            return;
          }
          under += seconds / RUN;
          if (under >= 1) {
            under = null;
            moves++;
            setAt((station = YOU));
            setWaiting(true);
          }
          place();
        });
    return () => {
      stopSizing();
      stopDrawing?.();
    };
  }, []);

  const job = JOBS[turns % JOBS.length];
  const rolls = turns ? "f-roll" : undefined;
  return (
    <>
      <div ref={works} className="f-works" data-waiting={waiting}>
        <div ref={train} aria-hidden="true" />
        <svg ref={hair} className="f-hair" aria-hidden="true">
          <path />
        </svg>
        <button
          ref={yes}
          type="button"
          className="f-yes"
          aria-label="Say yes: the wheels turn"
          onClick={() => press.current()}
        >
          Yes
        </button>
      </div>
      <ol className="f-rail" aria-hidden="true">
        {STATIONS.map(({ name }, i) => (
          <li key={name} data-on={i === at} style={{ "--i": i - YOU } as React.CSSProperties}>
            <i className={`mark ${markAt(i, at)}`} />
            {name}
          </li>
        ))}
        <li className="f-runner-way">
          <i ref={runner} className="f-runner" />
        </li>
      </ol>
      <div className="f-job" aria-hidden="true">
        <i className={`mark ${at === YOU ? "you" : at > YOU ? "done" : "next"}`} />
        <span>
          <strong key={turns} className={rolls}>
            {job.who}
          </strong>
        </span>
        <span>
          <b key={turns} className={rolls}>
            {job.what}
          </b>
        </span>
        <span>
          <b key={turns} className={rolls}>
            {job.sum}
          </b>
        </span>
        <span>
          <b key={at} className={turns || !waiting ? "f-when f-roll" : "f-when"} data-on={at === YOU}>
            {STATIONS[at].says}
          </b>
        </span>
      </div>
    </>
  );
}
