"use client";

import { useEffect, useRef } from "react";
import { between, isCalm, onResize, whileSeen } from "./motion";
import { layTrain, type Spec, type Train } from "./wheels";

const WIDE: Spec[] = [
  { teeth: 70, look: "line", to: -0.93 },
  { teeth: 46, look: "solid", to: 0.52 },
  { teeth: 74, look: "line" },
];
const PHONE: Spec[] = [
  { teeth: 70, look: "line", to: -0.95 },
  { teeth: 40, look: "solid", to: 0.5 },
  { teeth: 76, look: "line" },
];

/** The same wheels once more at the end, turned by the scrolling. */
export function Turning() {
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const element = box.current!;
    let wheels: Train | null = null;
    let travelled = 0;
    let speed = 0;
    let was = scrollY;

    const stopSizing = onResize(element, () => {
      const { clientWidth: width, clientHeight: height } = element;
      if (!width) return;
      const phone = width < 700;
      const size = phone ? 0.56 : between(width / 1440, 0.62, 1.25);
      wheels = layTrain(
        element,
        phone ? PHONE : WIDE,
        7 * size,
        width * (phone ? 0.16 : 0.7),
        phone ? height - 60 : height + 26 * size,
      );
      wheels.turn(travelled);
    });
    if (isCalm()) return stopSizing;

    const stopDrawing = whileSeen(element, (seconds) => {
      const moved = scrollY - was;
      was = scrollY;
      const push = between((moved / Math.max(seconds, 0.008)) * 0.22, -520, 520);
      speed += (push - speed) * (1 - Math.exp(-seconds * 5));
      travelled += (16 + speed) * seconds;
      wheels?.turn(travelled);
    });
    return () => {
      stopSizing();
      stopDrawing();
    };
  }, []);

  return <div ref={box} className="f-turning" aria-hidden="true" />;
}
