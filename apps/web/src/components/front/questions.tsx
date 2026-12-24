"use client";

import { useEffect, useRef, useState } from "react";
import { Ground } from "./ground";
import { isCalm } from "./motion";
import { Roll } from "./roll";

type Question = { ask: string; answer: string; Card: () => React.ReactNode };

/** Every answer comes with something to try. What they claim is what the code
 *  does: docs/adr 0014 to 0017 and 0022. */
const QUESTIONS: Question[] = [
  {
    ask: "Can it send something without me?",
    answer:
      "No. It can only write a draft. A separate part of the app sends it, and only after your yes, which you can take back for ten seconds.",
    Card: DraftCard,
  },
  {
    ask: "Whose address do letters come from?",
    answer:
      "Yours, once your Gmail is connected, each with a link to opt out. On this site only its owner can connect one for now: opening that to everyone takes a security review by Google. Everyone else approves a letter here and sends it themselves.",
    Card: AddressCard,
  },
  {
    ask: "Does it read all my mail?",
    answer:
      "No. It checks the sender and headers of new mail to find answers to letters it sent, and opens only those.",
    Card: MailCard,
  },
  {
    ask: "Where do the leads come from?",
    answer:
      "Hacker News, Remotive and Remote OK, when you press the button. Each posting is scored against work you have really done. With no project to point at, it can’t score above 59.",
    Card: FitCard,
  },
  {
    ask: "Which AI sees what my clients write?",
    answer:
      "Models on Groq or OpenRouter that don’t train on it. Gemini’s free tier does, so it is never given a client’s message.",
    Card: ModelsCard,
  },
  {
    ask: "Can the totals be wrong?",
    answer:
      "The model suggests the lines and hours. Sums, invoice numbers and due dates are worked out in code, and you read the letter before it goes.",
    Card: TotalCard,
  },
  {
    ask: "What does it cost?",
    answer:
      "Nothing. It runs on free model allowances, so on a busy day a draft can wait until there is room.",
    Card: CostCard,
  },
  {
    ask: "Does it take payments?",
    answer: "No. Clients pay you the way they do now, and you mark the invoice paid.",
    Card: PaidCard,
  },
];

/** How long a fold takes to open: `.f-fold` in front.css, and a little. */
const FOLD = 640;

export function Questions() {
  const [open, setOpen] = useState(0);
  const list = useRef<HTMLDivElement>(null);

  /* Opening one closes another, perhaps above it. The question under the
     pointer must not run away, so the page follows it until the folds rest. */
  function toggle(i: number, button: HTMLElement) {
    const top = button.getBoundingClientRect().top;
    const start = performance.now();
    let left = false;
    setOpen(open === i ? -1 : i);
    addEventListener("wheel", () => (left = true), { once: true, passive: true });
    addEventListener("touchmove", () => (left = true), { once: true, passive: true });
    const length = isCalm() ? 60 : FOLD;
    requestAnimationFrame(function keep() {
      if (left || performance.now() - start > length) return;
      const moved = button.getBoundingClientRect().top - top;
      if (moved) scrollBy({ top: moved, behavior: "instant" });
      requestAnimationFrame(keep);
    });
  }

  function onKeyDown(event: React.KeyboardEvent, i: number) {
    const by = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (!by) return;
    event.preventDefault();
    const buttons = list.current!.querySelectorAll<HTMLElement>(".f-ask");
    buttons[(i + by + buttons.length) % buttons.length].focus();
  }

  return (
    <div className="f-questions" ref={list}>
      {QUESTIONS.map(({ ask, answer, Card }, i) => (
        <div key={ask} className="f-q" data-open={open === i}>
          <h3>
            <button
              type="button"
              className="f-ask"
              id={`ask-${i}`}
              aria-expanded={open === i}
              aria-controls={`answer-${i}`}
              onClick={(event) => toggle(i, event.currentTarget)}
              onKeyDown={(event) => onKeyDown(event, i)}
            >
              <b>{ask}</b>
              <i />
            </button>
          </h3>
          <div className="f-fold" id={`answer-${i}`} role="region" aria-labelledby={`ask-${i}`}>
            <div>
              <div className="f-answer">
                <p>{answer}</p>
                <div className="f-try">
                  <Ground />
                  <div className="f-card">
                    <Card />
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

function Fact({
  mark,
  name,
  what,
  end,
  off,
}: {
  mark?: "you" | "held" | "done" | "next";
  name: string;
  what?: string;
  end?: string;
  off?: boolean;
}) {
  return (
    <div className="f-fact" data-off={off}>
      {mark && <i className={`mark ${mark}`} />}
      <strong>{name}</strong>
      {what && <span>{what}</span>}
      {end && <Roll className="f-end">{end}</Roll>}
    </div>
  );
}

function Switch({ label, on, flip }: { label: string; on: boolean; flip: () => void }) {
  return <button type="button" className="f-switch" role="switch" aria-checked={on} aria-label={label} onClick={flip} />;
}

/** The foot of a card: one thing to press, and a way back. */
function Once({
  on,
  set,
  button,
  hint,
  mark,
  done,
}: {
  on: boolean;
  set: (on: boolean) => void;
  button: React.ReactNode;
  hint: string;
  mark: "held" | "done";
  done: string;
}) {
  const foot = useRef<HTMLDivElement>(null);
  const was = useRef(on);
  useEffect(() => {
    if (was.current !== on) foot.current?.querySelector("button")?.focus({ preventScroll: true });
    was.current = on;
  }, [on]);
  return (
    <div className="f-fact f-foot-of" ref={foot}>
      {on ? (
        <>
          <i className={`mark ${mark}`} />
          <strong>{done}</strong>
          <button type="button" className="btn quiet f-end" onClick={() => set(false)}>
            Undo
          </button>
        </>
      ) : (
        <>
          <button type="button" className={mark === "held" ? "btn yes" : "btn"} onClick={() => set(true)}>
            {button}
          </button>
          <span className="f-end">{hint}</span>
        </>
      )}
    </div>
  );
}

function DraftCard() {
  const [on, set] = useState(false);
  return (
    <>
      <Fact name="Quote" what="for Priya Shah" end="$11,400" />
      <Fact
        mark={on ? "held" : "you"}
        name={on ? "Held" : "Draft"}
        what={on ? "for ten seconds, then it goes" : "waits for you"}
      />
      <Once
        on={on}
        set={set}
        button={
          <>
            <i />
            Approve
          </>
        }
        hint="Press it"
        mark="held"
        done="Approved"
      />
    </>
  );
}

function AddressCard() {
  const [on, set] = useState(true);
  return (
    <>
      <div className="f-fact">
        <strong>Gmail connected</strong>
        <Switch label="Gmail connected" on={on} flip={() => set(!on)} />
      </div>
      <Fact name="From" end={on ? "maya@okonkwo.example" : "your own mail app"} />
      <Fact name="After your yes" end={on ? "it goes from your address" : "you copy it and send it"} />
    </>
  );
}

function MailCard() {
  return (
    <>
      <Fact mark="next" name="Your bank" what="left closed" off />
      <Fact mark="done" name="Priya Shah" what="Re: Quote" end="opened" />
      <Fact mark="next" name="A newsletter" what="left closed" off />
      <Fact mark="next" name="A friend" what="left closed" off />
    </>
  );
}

function FitCard() {
  const [on, set] = useState(true);
  const fit = on ? 86 : 59;
  return (
    <>
      <Fact name="Stripe Billing migration" end="Remote OK" />
      <div className="f-fact">
        <strong>Fit</strong>
        <div className="f-meter" style={{ "--v": fit / 100 } as React.CSSProperties} />
        <Roll className="f-figure">{String(fit)}</Roll>
      </div>
      <div className="f-fact f-foot-of">
        <span>You have done one like it</span>
        <Switch label="You have done one like it" on={on} flip={() => set(!on)} />
      </div>
    </>
  );
}

function ModelsCard() {
  return (
    <>
      <Fact name="A message from Priya" end="goes to" />
      <Fact mark="done" name="Groq" end="yes, not trained on" />
      <Fact mark="done" name="OpenRouter" end="yes, not trained on" />
      <Fact mark="next" name="Gemini" end="never" off />
    </>
  );
}

const RATE = 95;

function TotalCard() {
  const [hours, setHours] = useState(120);
  const add = (by: number) => setHours((now) => Math.min(400, Math.max(10, now + by)));
  return (
    <>
      <div className="f-fact">
        <strong>Hours</strong>
        <div className="f-stepper">
          <button type="button" className="btn" aria-label="Ten hours fewer" onClick={() => add(-10)}>
            −
          </button>
          <b>{hours} hours</b>
          <button type="button" className="btn" aria-label="Ten hours more" onClick={() => add(10)}>
            +
          </button>
        </div>
      </div>
      <Fact name="Rate" end={`$${RATE} an hour`} />
      <div className="f-fact f-foot-of" aria-live="polite">
        <strong>Total</strong>
        <Roll className="f-figure">{`$${(hours * RATE).toLocaleString("en-US")}`}</Roll>
      </div>
    </>
  );
}

function CostCard() {
  return (
    <>
      <div className="f-fact">
        <strong>Clockwork</strong>
        <span className="f-figure">$0</span>
      </div>
      <Fact name="Card needed" end="none" />
      <Fact name="On a busy day" end="a draft may wait" />
    </>
  );
}

function PaidCard() {
  const [on, set] = useState(false);
  return (
    <>
      <Fact name="INV-0003" what="Priya Shah" end="$11,400" />
      <Fact mark={on ? "done" : "next"} name="Reminders" what={on ? "none will be written" : "start on Feb 17"} />
      <Once on={on} set={set} button="Mark as paid" hint="Due Feb 16" mark="done" done="Paid" />
    </>
  );
}
