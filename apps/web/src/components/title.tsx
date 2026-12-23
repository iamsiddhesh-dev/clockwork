"use client";

import { useLayoutEffect, useRef } from "react";

/** A page's headline. When a word in it changes, the new one rolls in. */
export function Title({ children: text }: { children: string }) {
  const heading = useRef<HTMLHeadingElement>(null);
  const was = useRef(text);

  useLayoutEffect(() => {
    const before = was.current.split(" ");
    was.current = text;
    if (before.join(" ") === text || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let turn = 0;
    heading.current?.querySelectorAll("b").forEach((word, i) => {
      if (before[i] === word.textContent?.trim()) return;
      word.animate([{ transform: "translateY(105%)" }, { transform: "none" }], {
        duration: 420,
        delay: 30 * turn++,
        easing: "cubic-bezier(.32,.72,0,1)",
        fill: "backwards",
      });
    });
  }, [text]);

  const words = text.split(" ");
  return (
    <h1 className="title" ref={heading} aria-label={text}>
      {words.map((word, i) => (
        <span className="word" key={i} aria-hidden="true">
          <b>{i < words.length - 1 ? `${word} ` : word}</b>
        </span>
      ))}
    </h1>
  );
}
