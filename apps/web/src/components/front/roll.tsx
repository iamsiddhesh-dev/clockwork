"use client";

import { useLayoutEffect, useRef } from "react";
import { CURVE, isCalm } from "./motion";

/** A figure or word that rolls in when it changes, and not before. */
export function Roll({ children: text, className }: { children: string; className?: string }) {
  const element = useRef<HTMLSpanElement>(null);
  const was = useRef(text);
  useLayoutEffect(() => {
    if (was.current === text) return;
    was.current = text;
    if (isCalm()) return;
    element.current!.animate(
      [
        { transform: "translateY(45%)", opacity: 0 },
        { transform: "none", opacity: 1 },
      ],
      { duration: 320, easing: CURVE },
    );
  }, [text]);
  return (
    <span ref={element} className={className}>
      {text}
    </span>
  );
}
