"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import { usePathname } from "next/navigation";
import { api, type Summary } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { useLive } from "@/lib/live";

type Theme = "dark" | "light";

type ShellValue = {
  theme: Theme;
  toggleTheme: () => void;
  ambient: boolean;
  toggleAmbient: () => void;
  summary: Summary | null;
  refreshSummary: () => void;
};

const ShellContext = createContext<ShellValue | null>(null);

export const THEME_KEY = "cw-theme";
export const AMBIENT_KEY = "cw-ambient";

/**
 * Reads and writes are wrapped because storage throws outright in some
 * contexts (private windows, embedded previews, browsers set to block
 * site data) rather than politely returning null -- and a theme
 * preference is not worth taking the whole app down for.
 */
function read(key: string, fallback: string): string {
  try {
    return window.localStorage.getItem(key) ?? fallback;
  } catch {
    return fallback;
  }
}
function write(key: string, value: string) {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    /* preference simply won't persist */
  }
}

/** How often the chrome re-checks for new work, and how often while a screen
 *  has the live connection open, where the check is only for a lost message
 *  and to move the clock on. */
const SUMMARY_POLL_MS = 30_000;
const SUMMARY_LIVE_POLL_MS = 60_000;

export function ShellProvider({ children }: { children: React.ReactNode }) {
  // Initialised from what the no-flash script already put on <html>, so
  // the first client render agrees with the server-sent markup instead
  // of flipping the theme after hydration.
  const [theme, setTheme] = useState<Theme>("dark");
  const [ambient, setAmbient] = useState(true);
  const [summary, setSummary] = useState<Summary | null>(null);

  // Read after mount rather than during render, and knowingly at the
  // cost of one extra render at startup.
  //
  // The lint rule against setState in an effect is right about the
  // general case and wrong about this one. The alternative is to read
  // localStorage in the initial state, which the server cannot do -- so
  // the server would render "dark" and the browser would render
  // "light", and React would hydrate a control into markup that
  // disagrees with it. Trading one render for a hydration mismatch is
  // the wrong way round.
  //
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setTheme(read(THEME_KEY, "dark") === "light" ? "light" : "dark");
    setAmbient(read(AMBIENT_KEY, "on") !== "off");
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    write(THEME_KEY, theme);
  }, [theme]);

  useEffect(() => {
    document.documentElement.dataset.ambient = ambient ? "on" : "off";
    write(AMBIENT_KEY, ambient ? "on" : "off");
  }, [ambient]);

  const refreshSummary = useCallback(() => {
    accessToken()
      .then((token) => api.summary(token))
      .then(setSummary)
      // Chrome-level polling: a failure here must never surface as an
      // error state over the page the user is actually reading. The
      // badge simply keeps its last known value.
      .catch(() => {});
  }, []);

  useLive(refreshSummary, {
    tables: ["approval", "agent_run"],
    everyMs: SUMMARY_POLL_MS,
    liveEveryMs: SUMMARY_LIVE_POLL_MS,
  });

  // Also on every page change: an approval or a run changes the badge and
  // the spend, and waiting for the next check made the box look stuck.
  const pathname = usePathname();
  useEffect(() => {
    refreshSummary();
  }, [refreshSummary, pathname]);

  const value = useMemo<ShellValue>(
    () => ({
      theme,
      toggleTheme: () => setTheme((t) => (t === "dark" ? "light" : "dark")),
      ambient,
      toggleAmbient: () => setAmbient((a) => !a),
      summary,
      refreshSummary,
    }),
    [theme, ambient, summary, refreshSummary],
  );

  return <ShellContext.Provider value={value}>{children}</ShellContext.Provider>;
}

export function useShell(): ShellValue {
  const ctx = useContext(ShellContext);
  if (!ctx) throw new Error("useShell must be used inside <ShellProvider>");
  return ctx;
}

/**
 * Runs before first paint so the page never flashes the wrong theme.
 * Inlined as a string because it has to execute ahead of React.
 */
export const PRELOAD_KEY = "cw-preloaded";

/**
 * Runs in <head>, before the browser paints anything.
 *
 * Theme and ambient are decided here, and so is the intro: switched on
 * from a React effect it would come after the first paint, and the form
 * would flash before the panel dropped over it. `data-preload` lets CSS
 * show and lift the panel with no JavaScript timing involved.
 */
export const NO_FLASH_SCRIPT = `
try {
  var t = localStorage.getItem('${THEME_KEY}');
  document.documentElement.dataset.theme = t === 'light' ? 'light' : 'dark';
  document.documentElement.dataset.ambient =
    localStorage.getItem('${AMBIENT_KEY}') === 'off' ? 'off' : 'on';
} catch (e) {
  document.documentElement.dataset.theme = 'dark';
  document.documentElement.dataset.ambient = 'on';
}
try {
  // Only the first time this browser arrives at onboarding, which is the
  // one page that renders the intro.
  var onboarding = location.pathname.indexOf('/onboarding') === 0;
  var reduced = window.matchMedia &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var seen = localStorage.getItem('${PRELOAD_KEY}') === '1';
  if (onboarding && !reduced && !seen) {
    document.documentElement.dataset.preload = 'on';
    localStorage.setItem('${PRELOAD_KEY}', '1');
  }
} catch (e) {
  // Storage throws outright in private windows: no intro there.
}
`.trim();
