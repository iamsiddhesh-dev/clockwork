"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { api, type SearchHit } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { cleanText } from "@/lib/humanize";
import { PAGES } from "./nav";

type Hit = { key: string; href: string; title: string; about: string };

const PLACES: Hit[] = [
  ...PAGES.map((page) => ({ key: page.href, href: page.href, title: page.label, about: "Page" })),
  { key: "profile", href: "/settings#profile", title: "Profile", about: "Settings" },
  { key: "intake", href: "/settings#intake", title: "Intake link", about: "Settings" },
  { key: "email", href: "/settings#email", title: "Email and Gmail", about: "Settings" },
  { key: "stops", href: "/settings#stops", title: "Don’t email", about: "Settings" },
  { key: "look", href: "/settings#look", title: "Light or dark", about: "Settings" },
  { key: "account", href: "/settings#account", title: "Account", about: "Settings" },
];

const KINDS: Record<SearchHit["kind"], string> = {
  opportunity: "Lead",
  thread: "Client",
  message: "Message",
  deal: "Deal",
  invoice: "Invoice",
  run: "Run",
};

/** The api needs two letters. */
const MIN_LETTERS = 2;
const PAUSE_MS = 160;
const MOST = 9;

/** Ctrl K, on every page: pages and settings at once, and everything in the
 *  workspace as you type. */
export function Finder({ open, onClose }: { open: boolean; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    if (open && !dialog.current?.open) dialog.current?.showModal();
    if (!open && dialog.current?.open) dialog.current.close();
  }, [open]);

  return (
    <dialog
      ref={dialog}
      className="finder"
      aria-label="Find"
      onClose={onClose}
      onClick={(event) => {
        if (event.target === dialog.current) onClose();
      }}
    >
      {/* Mounted per opening, so it always starts empty. */}
      {open && <Search onClose={onClose} />}
    </dialog>
  );
}

function Search({ onClose }: { onClose: () => void }) {
  const router = useRouter();
  const list = useRef<HTMLDivElement>(null);
  const [term, setTerm] = useState("");
  const [found, setFound] = useState<{ term: string; hits: Hit[]; failed?: boolean } | null>(null);
  const [at, setAt] = useState(0);
  const query = term.trim();

  useEffect(() => {
    if (query.length < MIN_LETTERS) return;
    let stale = false;
    const soon = window.setTimeout(async () => {
      try {
        const { hits } = await api.search(await accessToken(), query);
        if (stale) return;
        setFound({
          term: query,
          hits: hits.map((hit) => ({
            key: `${hit.kind}:${hit.id}`,
            href: hit.href,
            title: cleanText(hit.title),
            about: [KINDS[hit.kind], cleanText(hit.subtitle)].filter(Boolean).join(", "),
          })),
        });
      } catch {
        if (!stale) setFound({ term: query, hits: [], failed: true });
      }
    }, PAUSE_MS);
    return () => {
      stale = true;
      window.clearTimeout(soon);
    };
  }, [query]);

  const places = PLACES.filter((place) =>
    `${place.title} ${place.about}`.toLowerCase().includes(query.toLowerCase()),
  );
  const searching = query.length >= MIN_LETTERS && found?.term !== query;
  // What was found for the last words stays until the next is in.
  const hits = [...(query.length >= MIN_LETTERS ? (found?.hits ?? []) : []), ...places].slice(0, MOST);
  const chosen = Math.min(at, hits.length - 1);

  function onKeyDown(event: React.KeyboardEvent) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!hits.length) return;
      const next = (chosen + (event.key === "ArrowDown" ? 1 : hits.length - 1)) % hits.length;
      setAt(next);
      list.current?.children[next]?.scrollIntoView({ block: "nearest" });
    } else if (event.key === "Enter" && hits[chosen]) {
      event.preventDefault();
      onClose();
      router.push(hits[chosen].href);
    }
  }

  return (
    <>
      <input
        autoFocus
        value={term}
        onChange={(event) => {
          setTerm(event.target.value);
          setAt(0);
        }}
        onKeyDown={onKeyDown}
        placeholder="Find a client, a lead, an invoice or a setting"
        aria-label="Find"
        autoComplete="off"
        role="combobox"
        aria-expanded="true"
        aria-controls="hits"
        aria-activedescendant={hits.length ? `hit-${chosen}` : undefined}
      />
      <div className="hits" id="hits" role="listbox" aria-label="Found" ref={list}>
        {hits.map((hit, n) => (
          <Link
            key={hit.key}
            id={`hit-${n}`}
            href={hit.href}
            role="option"
            aria-selected={n === chosen}
            tabIndex={-1}
            prefetch={false}
            onClick={onClose}
            onPointerMove={() => setAt(n)}
          >
            <i className={`mark ${hit.about === "Page" ? "next" : "done"}`} />
            <span>{hit.title}</span>
            <span>{hit.about}</span>
          </Link>
        ))}
        {hits.length === 0 && (
          <p role="status">
            {searching
              ? "Looking"
              : found?.failed
                ? "Couldn’t search just now. Try again in a moment."
                : "Nothing by that name. Try a client, an invoice number or a posting."}
          </p>
        )}
      </div>
      <div className="finder-foot">
        <span>
          <kbd>↑</kbd>
          <kbd>↓</kbd>Move
        </span>
        <span>
          <kbd>Enter</kbd>Open
        </span>
        <span>
          <kbd>Esc</kbd>Close
        </span>
      </div>
    </>
  );
}
