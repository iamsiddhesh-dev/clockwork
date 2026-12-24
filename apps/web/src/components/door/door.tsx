"use client";

/** The pages outside the app: the form on the left, one orange panel on the
 *  right whose mark moves with the steps. On the way in, the panel becomes the
 *  band (sweep.ts). */

import { useLayoutEffect, useRef } from "react";
import { Mark } from "@/components/shell/logo";
import { initials } from "@/lib/words";
import { leaveFrom } from "./sweep";

export type Panel = {
  /** The headline, one line each. */
  lines: string[];
  /** The three places on the ruler. */
  marks: [string, string, string];
  /** Where the mark sits, or null to keep it going round. */
  at: number | null;
};

export function Door({
  children,
  panel,
  person,
  wide,
  branded,
}: {
  children: React.ReactNode;
  /** Left out where nothing should push a choice. */
  panel?: Panel;
  /** Whose page a stranger is on. */
  person?: { name: string; title: string | null } | null;
  wide?: boolean;
  /** Shows the logo on a page that has no panel. */
  branded?: boolean;
}) {
  const side = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const element = side.current;
    return () => {
      if (element) leaveFrom(element);
    };
  }, []);

  return (
    <div className={panel ? "door" : "door solo"}>
      <main className="door-way">
        {person ? (
          <div className="door-who">
            <b>{initials(person.name)}</b>
            <span>
              <strong>{person.name}</strong>
              {person.title && <span>{person.title}</span>}
            </span>
          </div>
        ) : (
          (panel || branded) && (
            <span className="logo">
              <Mark />
              Clockwork
            </span>
          )
        )}
        <div className={wide ? "door-enter wide" : "door-enter"}>{children}</div>
      </main>
      {panel && (
        <aside className="door-panel" ref={side} aria-hidden="true">
          {/* A new headline rises again. */}
          <h2 key={panel.lines.join()}>
            {panel.lines.map((line) => (
              <span key={line}>
                <b>{line}</b>
              </span>
            ))}
          </h2>
          <div
            className={panel.at === null ? "run loop" : "run"}
            style={{ "--k": panel.at === null ? 0 : panel.at - 1 } as React.CSSProperties}
          >
            {panel.marks.map((mark, i) => (
              <em key={i} className={panel.at === i ? "o" : undefined}>
                {mark}
              </em>
            ))}
            <i />
          </div>
        </aside>
      )}
    </div>
  );
}
