"use client";

import { useEffect, useRef, useState } from "react";
import { between, glide, isCalm, onResize, watch, whileSeen } from "./motion";
import { drawWheel, fontFor, layTrain, PITCH, type Train } from "./wheels";

/** What the agent has no tool for (docs/adr/0014, 0022): only a person does these. */
const ACTS = [
  {
    title: "Approve a letter",
    say: "Each one waits, with the reason it was written. After a yes you have ten seconds to take it back.",
    button: "Approve",
    before: "The quote is written",
    after: "It goes to Priya",
  },
  {
    title: "Mark a quote accepted",
    say: "Priya can agree in a reply. The invoice still isn’t written until you mark it.",
    button: "Accepted",
    before: "Priya agrees to it",
    after: "The invoice is written",
  },
  {
    title: "Mark an invoice paid",
    say: "Clockwork never sees your bank. You mark it, and that client hears no more about it.",
    button: "Paid",
    before: "The money arrives",
    after: "The reminders stop",
  },
];

const BIG = 84;
const YOURS = 44;
const YOURS_PHONE = 40;
/** The big wheels' centres are this many of their radii from the middle, so the
 *  outer teeth end on the page's margins at this many modules from it. */
const APART = 1.36;
const EDGE = (BIG / 2) * (APART + 1) + 1;

type Phase = "write" | "wait" | "drop" | "turn" | "done";

/** A gap in the movement. The first wheel does its part and stops; the last one
 *  can't be reached until a person puts theirs in. Everything comes to rest on a
 *  whole number of teeth, so it always drops in clean. */
export function Gap() {
  const stage = useRef<HTMLDivElement>(null);
  const train = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const before = useRef<HTMLParagraphElement>(null);
  const after = useRef<HTMLParagraphElement>(null);
  /** As wide as the page's own column. */
  const inner = useRef<HTMLDivElement>(null);
  const [act, setAct] = useState(0);
  const [reached, setReached] = useState(false);
  const run = useRef<{ press: () => void; pick: (i: number) => void }>({ press: () => {}, pick: () => {} });

  useEffect(() => {
    const box = stage.current!;
    const calm = isCalm();
    let wheels: Train | null = null;
    let solid: SVGSVGElement | null = null;
    let unit = 0;
    let high = 0;

    let current = 0;
    let phase: Phase = calm ? "wait" : "write";
    let time = 0;
    let used = false;
    let seen = false;
    let told = false;
    // Teeth gone by, in radians of pitch: all three together, and the first alone.
    let turned = 0;
    let alone = 0;
    // 1 is lifted out, 0 is in mesh. `fill` is how real the last wheel is.
    let lift = 1;
    let fill = 0;
    let start = { turned: 0, alone: 0, lift: 1, fill: 0 };
    const whole = (angle: number) => Math.round(angle / PITCH) * PITCH;

    function place() {
      if (!wheels || !solid) return;
      const [first, yours, last] = wheels.wheels;
      wheels.turn(turned * unit);
      first.element.style.transform = `rotate(${(-(turned + alone) * unit) / first.r}rad)`;
      solid.style.transform = last.element.style.transform;
      solid.style.opacity = String(fill);
      yours.element.style.translate = button.current!.style.translate = `0 ${-high * lift}px`;
    }

    function layOut() {
      const width = box.clientWidth;
      const height = box.clientHeight;
      if (!width) return;
      const phone = width < 700;
      const teeth = phone ? YOURS_PHONE : YOURS;
      unit = phone ? (width / 390) * 3.55 : inner.current!.clientWidth / 2 / EDGE;
      const big = (BIG * unit) / 2;
      const small = (teeth * unit) / 2;
      const across = big * APART;
      const up = Math.sqrt((big + small) ** 2 - across ** 2);
      const y = height + big * 0.1;
      high = phone ? 44 : unit * 11;
      const lean = Math.atan2(up, across);
      wheels = layTrain(
        train.current!,
        [
          { teeth: BIG, look: "solid", to: -lean },
          { teeth, look: "you", to: lean },
          { teeth: BIG, look: "line" },
        ],
        unit,
        width / 2 - across,
        y,
      );
      const [first, yours, last] = wheels.wheels;
      solid = drawWheel(BIG, unit, "solid");
      solid.style.left = `${last.x}px`;
      solid.style.top = `${last.y}px`;
      last.element.after(solid);

      const size = Math.round(small * (phone ? 1.14 : 1.02));
      Object.assign(button.current!.style, {
        left: `${yours.x - size / 2}px`,
        top: `${yours.y - size / 2}px`,
        width: `${size}px`,
        height: `${size}px`,
        fontSize: phone ? "17px" : fontFor(size, 0.19, 15, 31),
      });
      const top = `${Math.max(0, y - big - unit - (phone ? 70 : 66))}px`;
      before.current!.style.top = after.current!.style.top = top;
      before.current!.style.left = `${first.x}px`;
      after.current!.style.left = `${last.x}px`;
      place();
    }

    function begin(next: Phase) {
      phase = next;
      time = 0;
      start = { turned, alone, lift, fill };
    }
    function tell(on: boolean) {
      told = on;
      setReached(on);
    }
    function pick(i: number) {
      current = i;
      setAct(i);
      tell(false);
      turned = whole(turned);
      alone = whole(alone);
      if (!calm) return begin("write");
      lift = 1;
      fill = 0;
      place();
    }
    const next = () => pick((current + 1) % ACTS.length);

    function press() {
      if (phase !== "wait" && phase !== "write") return;
      if (calm) {
        if (fill) return next();
        lift = 0;
        fill = 1;
        tell(true);
        place();
        return;
      }
      alone = whole(alone);
      begin("drop");
    }

    function draw(seconds: number) {
      if (!seen && phase === "wait") return;
      time += seconds;
      if (phase === "wait") {
        if (!used && time > 1.5) press();
      } else if (phase === "done") {
        if (time > (used ? 2.2 : 1.3)) next();
      } else {
        if (phase === "write") {
          const k = time / 1.5;
          alone = start.alone + glide(k) * PITCH * 7;
          lift = start.lift + (1 - start.lift) * glide(time / 0.9);
          fill = start.fill * (1 - glide(time / 0.7));
          if (k >= 1) begin("wait");
        } else if (phase === "drop") {
          const k = between(time / 0.62, 0, 1);
          lift = start.lift * (1 - k * k * (3 - 2 * k));
          if (k === 1) begin("turn");
        } else {
          const k = time / 3;
          turned = start.turned + glide(k) * PITCH * 22;
          fill = glide((k - 0.2) / 0.45);
          if (k > 0.42 && !told) tell(true);
          if (k >= 1) begin("done");
        }
        place();
      }
    }

    run.current = {
      press: () => {
        used = true;
        press();
      },
      pick: (i) => {
        used = true;
        pick(i);
      },
    };
    const stops = [
      onResize(box, layOut),
      watch(box, (on) => (seen = on), 0.5),
      calm ? () => {} : whileSeen(box, draw),
    ];
    return () => stops.forEach((stop) => stop());
  }, []);

  const { button: verb, title, before: written, after: then } = ACTS[act];
  return (
    <>
      <div className="f-gap" ref={stage}>
        <div ref={train} aria-hidden="true" />
        <p className="f-side f-before" ref={before}>
          <i className="mark done" />
          <span key={act}>{written}</span>
        </p>
        <p className="f-side f-after" ref={after} data-on={reached}>
          <i className={reached ? "mark done" : "mark next"} />
          <span key={act}>{then}</span>
        </p>
        <button ref={button} type="button" className="f-hub" aria-label={title} onClick={() => run.current.press()}>
          {verb}
        </button>
      </div>
      <div className="f-wrap">
        <div className="f-acts" ref={inner}>
          {ACTS.map(({ title, say }, i) => (
            <button key={title} type="button" aria-pressed={i === act} onClick={() => run.current.pick(i)}>
              <strong>{title}</strong>
              <span>{say}</span>
            </button>
          ))}
        </div>
      </div>
    </>
  );
}
