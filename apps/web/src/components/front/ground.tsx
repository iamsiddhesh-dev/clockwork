"use client";

import { useEffect, useRef } from "react";
import { isCalm, watch, whileSeen } from "./motion";
import { paint } from "./paint";

/** The warm painted ground behind a letter. It drifts, slowly; without webgl
 *  the flat colour under it stays. */
export function Ground() {
  const canvas = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const element = canvas.current!;
    if (isCalm()) return watch(element, (on) => on && paint(element, 40));
    let time = 36;
    let odd = false;
    let was = 0;
    return whileSeen(element, (seconds) => {
      time += seconds;
      // Every second frame is plenty for something this slow.
      odd = !odd;
      if (odd && element.clientWidth === was) return;
      was = element.clientWidth;
      paint(element, time);
    });
  }, []);

  return <canvas ref={canvas} className="f-paint" aria-hidden="true" />;
}
