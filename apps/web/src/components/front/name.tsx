"use client";

import { useEffect, useRef } from "react";
import { between, isCalm, watch } from "./motion";

const NAME = [..."Clockwork"];
/** How many letters to each side of the pointer rise with it. */
const REACH = 1.9;

/** The name across the foot of the page, standing a little below its last line.
 *  The letters rise into it, and later toward the pointer. */
export function Name() {
  const box = useRef<HTMLDivElement>(null);
  const name = useRef<HTMLAnchorElement>(null);

  useEffect(() => {
    const element = name.current!;
    if (isCalm()) return;
    element.dataset.rise = "below";
    let settled: number | undefined;
    const stop = watch(
      box.current!,
      (on) => {
        if (!on) return;
        stop();
        element.dataset.rise = "in";
        // After that the letters answer the pointer, all at once.
        settled = window.setTimeout(() => (element.dataset.rise = "up"), 1100);
      },
      0.15,
    );
    return () => {
      stop();
      window.clearTimeout(settled);
    };
  }, []);

  function lift(clientX: number | null) {
    const letters = [...name.current!.children] as HTMLElement[];
    if (name.current!.dataset.rise !== "up") return;
    const wide = (name.current!.offsetWidth / letters.length) * REACH;
    for (const letter of letters) {
      const box = letter.getBoundingClientRect();
      const near =
        clientX === null ? 0 : between(1 - Math.abs(clientX - box.left - box.width / 2) / wide, 0, 1);
      letter.style.transform = near ? `translateY(${-near * near * (3 - 2 * near) * 13}%)` : "";
    }
  }

  return (
    <div
      ref={box}
      className="f-namebox"
      onPointerMove={(event) => event.pointerType !== "touch" && lift(event.clientX)}
      onPointerLeave={() => lift(null)}
    >
      <a ref={name} className="f-name" href="#top" aria-label="Clockwork, back to the top">
        {NAME.map((letter, i) => (
          <b key={i} aria-hidden="true" style={{ "--i": i } as React.CSSProperties}>
            {letter}
          </b>
        ))}
      </a>
    </div>
  );
}
