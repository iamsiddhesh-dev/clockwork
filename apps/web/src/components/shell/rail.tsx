"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { Mark } from "./logo";
import { countOf, pageAt, PAGES, type NavPage } from "./nav";
import { useShell } from "./shell-context";

const ROW = 42;
const APART = 20;

/** Half a turn for every move, one way down and the other way up. */
function useTurn(at: number): number {
  const [last, setLast] = useState({ at, turn: 45 });
  if (at !== last.at && at >= 0) {
    setLast({ at, turn: last.at < 0 ? 45 : last.turn + (at > last.at ? 180 : -180) });
  }
  return last.turn;
}

function Count({ page }: { page: NavPage }) {
  const { summary } = useShell();
  const n = countOf(page.key, summary);
  if (!n) return null;
  return (
    <span key={n} className={page.key === "approvals" ? "count you" : "count"}>
      {n > 99 ? "99+" : n}
    </span>
  );
}

function initials(name: string | null | undefined): string {
  const words = (name ?? "").trim().split(/\s+/).filter(Boolean);
  if (!words.length) return "";
  return (words[0][0] + (words.length > 1 ? words.at(-1)![0] : "")).toUpperCase();
}

const MAILBOX = {
  connected: { mark: "on", text: "Gmail connected" },
  lapsed: { mark: "bad", text: "Gmail needs you" },
  none: { mark: "next", text: "Gmail not connected" },
};

export function Rail({ onFind }: { onFind: () => void }) {
  const { summary } = useShell();
  const active = pageAt(usePathname());
  const at = PAGES.findIndex((page) => page === active);
  const turn = useTurn(at);
  const top = at * ROW + (PAGES.slice(0, at + 1).some((page) => page.apart) ? APART : 0);
  const mailbox = summary && MAILBOX[summary.mailbox ?? "none"];

  return (
    <aside className="rail">
      <Link
        href="/today"
        className="logo"
        data-whole={summary !== null && summary.pending_approvals === 0}
      >
        <Mark />
        Clockwork
      </Link>
      <button type="button" className="find" onClick={onFind} aria-label="Find">
        <svg width="16" height="16" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
          <circle cx="7" cy="7" r="4.7" />
          <path d="M10.5 10.5 14.5 14.5" />
        </svg>
        Find
        <span>
          <kbd>Ctrl</kbd>
          <kbd>K</kbd>
        </span>
      </button>
      <nav className="nav" aria-label="Main">
        {at >= 0 && (
          <div className="slab" style={{ transform: `translateY(${top}px)` }}>
            <i style={{ transform: `rotate(${turn}deg)` }} />
          </div>
        )}
        {PAGES.map((page) => (
          <Link
            key={page.key}
            href={page.href}
            data-apart={page.apart}
            aria-current={page === active ? "page" : undefined}
          >
            {page.label}
            <Count page={page} />
          </Link>
        ))}
      </nav>
      <Link href="/settings" className="me" aria-label="Settings and account">
        <b>{initials(summary?.name)}</b>
        <span>
          <strong>{summary?.name}</strong>
          <small>
            {mailbox && (
              <>
                <i className={`mark ${mailbox.mark}`} />
                {mailbox.text}
              </>
            )}
          </small>
        </span>
      </Link>
    </aside>
  );
}

/** The same pages at the foot of a phone. Activity is reached from Today,
 *  settings from the initials at the top. */
export function Tabs() {
  const active = pageAt(usePathname());
  const pages = PAGES.slice(0, 5);
  const at = pages.findIndex((page) => page === active);
  const turn = useTurn(at);
  return (
    <nav className="tabs" aria-label="Main, phone">
      <div
        className="slab-foot"
        style={{ transform: `translateX(${Math.max(at, 0) * 100}%)`, opacity: at < 0 ? 0 : 1 }}
      >
        <i style={{ transform: `rotate(${turn}deg)` }} />
      </div>
      {pages.map((page) => (
        <Link key={page.key} href={page.href} aria-current={page === active ? "page" : undefined}>
          {page.label}
          <Count page={page} />
        </Link>
      ))}
    </nav>
  );
}
