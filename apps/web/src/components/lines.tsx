"use client";

import Link from "next/link";
import { useLayoutEffect, useRef } from "react";

export type LineMark = "you" | "held" | "agent" | "done" | "next" | "bad";

type LineProps = {
  /** The same thing keeps the same key wherever it moves on the page. */
  id: string;
  mark: LineMark;
  name: React.ReactNode;
  what: React.ReactNode;
  amount?: React.ReactNode;
  when?: React.ReactNode;
  late?: boolean;
  href?: string | null;
  /** What it is about on the clock: a letter's id or a conversation's. */
  about?: string | null;
};

/** One row, the same five columns on every page: mark, name, what, amount,
 *  when. */
export function Line({ id, mark, name, what, amount, when, late, href, about }: LineProps) {
  const inside = (
    <>
      <i className={`mark ${mark}`} />
      <strong>{name}</strong>
      <span className="what">{what}</span>
      <span className={late ? "amount late" : "amount"}>{amount}</span>
      <span className="when">{when}</span>
      <i className="go" />
    </>
  );
  if (!href) {
    return (
      <div className="line" data-line={id} data-about={about ?? undefined}>
        {inside}
      </div>
    );
  }
  return (
    <Link className="line" href={href} data-line={id} data-about={about ?? undefined}>
      {inside}
    </Link>
  );
}

export function Group({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <h2 className="group" data-group={title}>
      {title}
      {children}
    </h2>
  );
}

const TIMING = { duration: 420, easing: "cubic-bezier(.32,.72,0,1)", fill: "backwards" } as const;

/** A list of groups and lines. Lines that stay slide to their new place,
 *  lines that change group fade in there. */
export function Lines({ children }: { children: React.ReactNode }) {
  const list = useRef<HTMLDivElement>(null);
  const was = useRef<Map<string, { group: string; top: number }> | null>(null);

  useLayoutEffect(() => {
    const now = new Map<string, { group: string; top: number }>();
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    let group = "";
    for (const element of list.current?.children ?? []) {
      const { group: title, line } = (element as HTMLElement).dataset;
      if (title) group = title;
      const key = title ? `group:${title}` : line;
      if (!key) continue;
      const top = (element as HTMLElement).offsetTop;
      now.set(key, { group, top });
      if (!was.current || still) continue;
      const before = was.current.get(key);
      if (before?.group === group) {
        if (before.top !== top) {
          element.animate(
            [{ transform: `translateY(${before.top - top}px)` }, { transform: "none" }],
            TIMING,
          );
        }
      } else {
        element.animate([{ opacity: 0 }, { opacity: 1 }], { ...TIMING, delay: 120 });
      }
    }
    was.current = now;
  });

  return <div ref={list}>{children}</div>;
}
