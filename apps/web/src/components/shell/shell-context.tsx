"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import { usePathname } from "next/navigation";
import { api, type Summary } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { useLive } from "@/lib/live";
import { applyLook, readLook, watchLook, type Look } from "./look";

type ShellValue = {
  /** Null until it has been read once. */
  summary: Summary | null;
  refreshSummary: () => void;
};

const ShellContext = createContext<ShellValue | null>(null);

/** How often the frame re-checks for new work, and how often while a screen
 *  has the live connection open, where the check is only for a lost message
 *  and to move the clock on. */
const SUMMARY_POLL_MS = 30_000;
const SUMMARY_LIVE_POLL_MS = 60_000;

export function ShellProvider({ children }: { children: React.ReactNode }) {
  const [summary, setSummary] = useState<Summary | null>(null);

  const refreshSummary = useCallback(() => {
    accessToken()
      .then((token) => api.summary(token))
      .then(setSummary)
      // The frame must never put an error over the page someone is reading.
      // It keeps the last values it had.
      .catch(() => {});
  }, []);

  useLive(refreshSummary, {
    tables: ["approval", "agent_run"],
    everyMs: SUMMARY_POLL_MS,
    liveEveryMs: SUMMARY_LIVE_POLL_MS,
  });

  // Also on every page change: opening a conversation or deciding on a letter
  // changes the counts.
  const pathname = usePathname();
  useEffect(() => {
    refreshSummary();
  }, [refreshSummary, pathname]);

  const value = useMemo(() => ({ summary, refreshSummary }), [summary, refreshSummary]);
  return <ShellContext.Provider value={value}>{children}</ShellContext.Provider>;
}

export function useShell(): ShellValue {
  const shell = useContext(ShellContext);
  if (!shell) throw new Error("useShell must be used inside <ShellProvider>");
  return shell;
}

/** What a page of letters shows, as far as the summary can tell. */
function lettersIn(summary: Summary): string {
  const { pending_approvals, sending, unread, late, moments } = summary;
  const marks = moments.map((moment) => moment.kind + moment.id);
  return [pending_approvals, sending, unread, late, ...marks].join();
}

/** Calls `refresh` when the summary comes back different. A page that polls
 *  asks for the summary alone, and reads its lists again only then. */
export function useSummaryChange(refresh: () => void) {
  const { summary } = useShell();
  const letters = summary && lettersIn(summary);
  const last = useRef(letters);
  useEffect(() => {
    const before = last.current;
    last.current = letters;
    if (before !== null && before !== letters) refresh();
    // Only a change in what it says counts, not a new function.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [letters]);
}

/** Light or dark, and how to change it. */
export function useLook(): [Look, (look: Look) => void] {
  return [useSyncExternalStore(watchLook, readLook, () => "light"), applyLook];
}
