"use client";

import { useEffect, useRef } from "react";
import { isCalm, watch } from "./motion";

/** A heading whose lines rise into place when it is scrolled to. It is there
 *  from the start for a reader without scripts, or one who lands on it. */
export function Rise({ lines, className = "f-h2" }: { lines: string[]; className?: string }) {
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    const element = heading.current;
    if (!element || isCalm() || element.getBoundingClientRect().top < innerHeight) return;
    element.dataset.rise = "below";
    return watch(
      element,
      (on) => {
        if (on) element.dataset.rise = "in";
      },
      0.2,
    );
  }, []);

  return (
    <h2 ref={heading} className={className}>
      <Lines lines={lines} />
    </h2>
  );
}

export function Lines({ lines }: { lines: string[] }) {
  return lines.map((line) => (
    <span key={line} className="f-l">
      <b>{line} </b>
    </span>
  ));
}
