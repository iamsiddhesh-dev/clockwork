"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Ground } from "./ground";
import { CURVE, isCalm, watch } from "./motion";
import { Words } from "./words";

type Step = {
  kind: string;
  day: string;
  why: string;
  /** When Clockwork looks again. Left out once it is paid. */
  then?: string;
  text: string[];
};

const STEPS: Step[] = [
  {
    kind: "Pitch",
    day: "Dec 17",
    why: "You picked a lead that scored 86",
    then: "Looks again on Dec 21",
    text: [
      "Hi,",
      "I moved a SaaS company from a home-made billing system to Stripe last year, plans, proration and failed payments included. Your posting reads like the same job.",
      "I could start with a one-week look at the current setup and a written plan, so you know the cost before committing.",
      "Maya",
    ],
  },
  {
    kind: "Reply",
    day: "Dec 19",
    why: "Priya asks what it would take",
    then: "Looks again on Dec 22",
    text: [
      "Hi Priya,",
      "Two things before I can price it. How are your subscriptions set up today: fixed plans, usage, or a mix? And does anything read the invoices afterwards, such as your accounting?",
      "With that I can send you a fixed number of hours.",
      "Maya",
    ],
  },
  {
    kind: "Quote",
    day: "Dec 24",
    why: "Both questions are answered",
    then: "Looks again on Dec 29",
    text: [
      "Hi Priya,",
      "Fixed plans with two add-ons is a clean shape to move, and the Xero export can go at the same time.",
      "The full migration comes to **$11,400**: 120 hours at $95, over four weeks. It covers the plans and add-ons, a staged retry for failed payments, and the export.",
      "If that works for you, I can start on January 5.",
      "Maya",
    ],
  },
  {
    kind: "Invoice",
    day: "Feb 2",
    why: "Priya accepted, and the work is done",
    then: "Checks for payment on Feb 17",
    text: [
      "Hi Priya,",
      "Every customer is on the new plans and the first export reached Xero this morning. Thank you for four good weeks.",
      "INV-0003 is for **$11,400**, due on February 16.",
      "Maya",
    ],
  },
  {
    kind: "Reminder",
    day: "Feb 17",
    why: "It was due yesterday",
    then: "Checks again on Feb 24",
    text: [
      "Hi Priya,",
      "INV-0003 for **$11,400** was due yesterday. It may simply have slipped past.",
      "Shall I send it again?",
      "Maya",
    ],
  },
  {
    kind: "Paid",
    day: "Feb 20",
    why: "You marked it paid",
    text: ["Sixty-five days from the pitch to the money. You said yes five times."],
  },
];

const TIMING = { duration: 560, easing: CURVE };
/** How long an approved letter is held here, pressed or shown. The app's ten
 *  seconds would be a long wait on a front page. */
const HOLD = 2000;
const HOLD_SHOWN = 1000;
const PACE = 3500;

/** One job from the pitch to the money. It plays by itself until someone takes
 *  over, and then each letter waits for them. */
export function Letters() {
  const story = useRef<HTMLDivElement>(null);
  const pile = useRef<HTMLDivElement>(null);
  const sheet = useRef<HTMLElement>(null);
  const foot = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState(0);
  /** How long this letter is being held, 0 while it waits. */
  const [held, setHeld] = useState(0);
  const [pressed, setPressed] = useState(false);
  const [taken, setTaken] = useState(false);
  const [note, setNote] = useState(false);
  const [seen, setSeen] = useState(false);

  const step = STEPS[at];
  const paid = !step.then;
  const came = useRef(at);
  /** Whether the button that was pressed should keep the keyboard. */
  const focused = useRef(false);

  /* A copy of the letter leaves; the next one is already lying under it. */
  function turnTo(next: number) {
    const letter = sheet.current!;
    if (!isCalm()) {
      const copy = letter.cloneNode(true) as HTMLElement;
      copy.inert = true;
      copy.setAttribute("aria-hidden", "true");
      copy.classList.add("f-leaving");
      pile.current!.append(copy);
      copy.animate(
        [{ transform: "none", opacity: 1 }, { transform: "translateY(-54px) scale(.985)", opacity: 0 }],
        { ...TIMING, fill: "forwards" },
      ).onfinish = () => copy.remove();
    }
    focused.current = foot.current!.contains(document.activeElement);
    setHeld(0);
    setPressed(false);
    setNote(false);
    setAt(next);
  }

  // The pile moves up one, before the browser paints the new letter.
  useLayoutEffect(() => {
    if (came.current === at) return;
    came.current = at;
    if (focused.current) foot.current!.querySelector("button")?.focus({ preventScroll: true });
    if (isCalm()) return;
    const [back, near] = pile.current!.querySelectorAll<HTMLElement>(":scope > i");
    sheet.current!.animate([{ transform: "translateY(12px) scaleX(.965)" }, { transform: "none" }], TIMING);
    near.animate([{ transform: "translateY(24px) scaleX(.93)", opacity: 0.55 }, {}], TIMING);
    back.animate([{ transform: "translateY(34px) scaleX(.9)", opacity: 0 }, {}], TIMING);
  }, [at]);

  useEffect(() => watch(story.current!, setSeen, 0.4), []);

  // An approved letter goes once it has been held.
  useEffect(() => {
    if (!held) return;
    const timer = window.setTimeout(() => turnTo(at + 1), held);
    return () => window.clearTimeout(timer);
  }, [held, at]);

  // Shown by itself: a moment to read, the button goes down, the letter goes.
  useEffect(() => {
    if (taken || !seen || held || isCalm()) return;
    const timer = window.setTimeout(() => {
      if (!STEPS[at].then) return turnTo(0);
      setPressed(true);
      window.setTimeout(() => setHeld((ms) => ms || HOLD_SHOWN), 170);
    }, PACE);
    return () => window.clearTimeout(timer);
  }, [taken, seen, held, at]);

  function take(what: () => void) {
    setTaken(true);
    what();
  }

  return (
    <div className="f-story" ref={story}>
      <ol className="f-steps">
        {STEPS.map(({ kind, day, why }, i) => (
          <li key={kind} data-at={i === at ? "now" : i < at ? "past" : undefined}>
            <i className={`mark ${i < at || (i === at && paid) ? "done" : i > at ? "next" : held ? "held" : "you"}`} />
            <strong>{kind}</strong>
            <span className="tabular-nums">{day}</span>
            <small>{why}</small>
          </li>
        ))}
      </ol>
      <div className="f-ground">
        <Ground />
        <div className="f-pile" ref={pile}>
          <i />
          <i />
          <article className="letter" ref={sheet} aria-label="A sample letter">
            <div className="letter-to">
              <h3>{step.kind}</h3>
              <span>{paid ? "INV-0003" : "To priya@whitecliff.example"}</span>
            </div>
            <div className="letter-text">
              {paid && <p className="f-sum">$11,400</p>}
              <Words text={step.text} />
            </div>
            <div className="letter-foot" ref={foot}>
              {paid ? (
                <button type="button" className="btn" onClick={() => take(() => turnTo(0))}>
                  Run it again
                </button>
              ) : held ? (
                <>
                  <i className="mark held" />
                  <span>Approved</span>
                  <button type="button" className="btn quiet" onClick={() => take(() => setHeld(0))}>
                    Undo
                  </button>
                </>
              ) : (
                <>
                  <button
                    type="button"
                    className="btn yes"
                    data-pressed={pressed}
                    onClick={() => take(() => setHeld(HOLD))}
                  >
                    <i />
                    Approve
                  </button>
                  <button type="button" className="btn" onClick={() => take(() => setNote(true))}>
                    Edit
                  </button>
                </>
              )}
              {step.then && <span className="end">{note ? "In the app you can change any of it" : step.then}</span>}
            </div>
          </article>
        </div>
      </div>
    </div>
  );
}
