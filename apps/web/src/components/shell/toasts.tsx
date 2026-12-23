"use client";

import Link from "next/link";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

export type Toast = {
  /** A second one with the same id takes the first one's place. */
  id: string;
  mark: "held" | "done" | "next" | "bad" | "agent";
  text: string;
  /** How long it stays. */
  ms: number;
  undo?: () => void;
  link?: { href: string; label: string };
  /** A bar that empties over this long: how much of the hold is left. */
  drainMs?: number;
};

type ToastsValue = { show: (toast: Toast) => void; hide: (id: string) => void };

const ToastsContext = createContext<ToastsValue | null>(null);

const LEAVE_MS = 250;

/** Whether a key press belongs to something being typed. */
export function typing(event: KeyboardEvent): boolean {
  const at = event.target as HTMLElement | null;
  return Boolean(
    at?.isContentEditable || (at && /^(INPUT|TEXTAREA|SELECT)$/.test(at.tagName)),
  );
}

export function ToastsProvider({ children }: { children: React.ReactNode }) {
  const [toasts, setToasts] = useState<(Toast & { leaving?: boolean; n: number })[]>([]);
  const timers = useRef(new Map<string, number>());
  const count = useRef(0);

  const hide = useCallback((id: string) => {
    window.clearTimeout(timers.current.get(id));
    setToasts((all) => all.map((t) => (t.id === id ? { ...t, leaving: true } : t)));
    timers.current.set(
      id,
      window.setTimeout(() => {
        timers.current.delete(id);
        setToasts((all) => all.filter((t) => t.id !== id));
      }, LEAVE_MS),
    );
  }, []);

  const show = useCallback(
    (toast: Toast) => {
      window.clearTimeout(timers.current.get(toast.id));
      const next = ++count.current;
      setToasts((all) => {
        const same = all.find((t) => t.id === toast.id && t.mark === toast.mark && !t.leaving);
        // The same news with an Undo added stays where it is.
        if (same) return all.map((t) => (t === same ? { ...toast, n: same.n } : t));
        return [...all.filter((t) => t.id !== toast.id), { ...toast, n: next }];
      });
      timers.current.set(toast.id, window.setTimeout(() => hide(toast.id), toast.ms));
    },
    [hide],
  );

  useEffect(() => {
    const running = timers.current;
    return () => running.forEach((timer) => window.clearTimeout(timer));
  }, []);

  // z takes back the latest thing that can be.
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "z" || event.ctrlKey || event.metaKey || event.altKey) return;
      if (typing(event) || document.querySelector("dialog[open]")) return;
      const last = toasts.findLast((t) => t.undo && !t.leaving);
      if (!last) return;
      event.preventDefault();
      last.undo?.();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [toasts]);

  const value = useMemo(() => ({ show, hide }), [show, hide]);
  return (
    <ToastsContext.Provider value={value}>
      {children}
      <div className="toasts" role="status">
        {toasts.map((toast) => (
          <div key={toast.n} className="toast" data-leaving={toast.leaving}>
            <i className={`mark ${toast.mark}`} />
            <span>{toast.text}</span>
            {toast.link && <Link href={toast.link.href}>{toast.link.label}</Link>}
            {toast.undo && !toast.leaving && (
              <button type="button" onClick={toast.undo}>
                Undo
              </button>
            )}
            {toast.drainMs && <s style={{ animationDuration: `${toast.drainMs}ms` }} />}
          </div>
        ))}
      </div>
    </ToastsContext.Provider>
  );
}

export function useToasts(): ToastsValue {
  const toasts = useContext(ToastsContext);
  if (!toasts) throw new Error("useToasts must be used inside <ToastsProvider>");
  return toasts;
}
