/**
 * Keeping a screen current.
 *
 * The database says when something of this workspace's changes, on a private
 * channel of Supabase Realtime (apps/agent/db/027_live_updates.sql). The
 * message only names the table: what changed is read through the api, as
 * before. One connection for the tab, open while a screen that waits for
 * changes is up (approvals, runs). The app's frame listens on it then and
 * never opens it, so no other page pays for the library.
 *
 * Polling stays underneath, for a browser or network that can't hold the
 * connection and for a message that never arrives: often without the
 * connection, rarely with it, never while the tab is out of sight.
 */

import { useEffect, useRef, useSyncExternalStore } from "react";
import type { RealtimeClient } from "@supabase/realtime-js";
import { accessToken, liveChannel } from "./account";

export type LiveTable = "approval" | "agent_run";

/** `null`: anything may have changed, as after the connection was down. */
type Listener = (table: LiveTable | null) => void;

/** One run writes several changes within moments of each other. */
const SETTLE_MS = 300;
/** Joined this long after the page has loaded. The screen already has what
 *  the server sent, and fetching the library sooner made the largest paint
 *  half a second later (docs/perf/pages.md). */
const JOIN_AFTER_MS = 2000;

const listeners = new Set<Listener>();
/** How many of the screens up now want the connection open. */
let holders = 0;
const watchers = new Set<() => void>();
let connected = false;
let client: RealtimeClient | null = null;
/** Which connection is wanted: one that was still being made when the last
 *  screen left must not stay open. */
let wanted = 0;

function setConnected(next: boolean) {
  if (connected === next) return;
  connected = next;
  watchers.forEach((watcher) => watcher());
}

function emit(table: LiveTable | null) {
  listeners.forEach((listener) => listener(table));
}

function settled(): Promise<void> {
  return new Promise((resolve) => {
    const wait = () => window.setTimeout(resolve, JOIN_AFTER_MS);
    if (document.readyState === "complete") wait();
    else window.addEventListener("load", wait, { once: true });
  });
}

async function connect() {
  const mine = ++wanted;
  await settled();
  if (mine !== wanted) return;
  const [{ url, key, userId }, { RealtimeClient }] = await Promise.all([
    liveChannel(),
    // Its own file, so no page waits for it.
    import("@supabase/realtime-js"),
  ]);
  if (mine !== wanted) return;
  client = new RealtimeClient(`${url.replace(/^http/, "ws")}/realtime/v1`, {
    params: { apikey: key },
    accessToken: () => accessToken().catch(() => null),
  });
  // A private channel is joined with the user's token, so it goes in first.
  await client.setAuth();
  if (mine !== wanted) return;
  client
    .channel(`user:${userId}`, { config: { private: true } })
    .on("broadcast", { event: "changed" }, ({ payload }) => emit(payload.table))
    .subscribe((status) => {
      if (mine !== wanted) return;
      setConnected(status === "SUBSCRIBED");
      // Whatever changed before now was not heard.
      if (status === "SUBSCRIBED") emit(null);
    });
}

function listen(listener: Listener, holds: boolean): () => void {
  listeners.add(listener);
  // Failing leaves the screen polling, which is all it did before.
  if (holds && holders++ === 0) void connect().catch(() => {});
  return () => {
    listeners.delete(listener);
    if (!holds || --holders > 0) return;
    wanted += 1;
    void client?.disconnect();
    client = null;
    setConnected(false);
  };
}

function watch(watcher: () => void): () => void {
  watchers.add(watcher);
  return () => watchers.delete(watcher);
}

type Options = {
  tables: readonly LiveTable[];
  /** Open the connection while this screen is up, not only use an open one. */
  connects?: boolean;
  /** Poll this often without the connection. Left out: don't. */
  everyMs?: number;
  /** And this often with it, in case a message was lost. */
  liveEveryMs?: number;
};

/** Calls `refresh` when one of `tables` changes, when the tab is looked at
 *  again, and on the polling above. */
export function useLive(
  refresh: () => void,
  { tables, connects = false, everyMs, liveEveryMs }: Options,
) {
  const live = useSyncExternalStore(
    watch,
    () => connected,
    () => false,
  );
  const latest = useRef({ refresh, tables });
  useEffect(() => {
    latest.current = { refresh, tables };
  });

  useEffect(() => {
    let settling: number | undefined;
    const soon = () => {
      // Out of sight: coming back reads it anyway.
      if (document.hidden) return;
      window.clearTimeout(settling);
      settling = window.setTimeout(() => latest.current.refresh(), SETTLE_MS);
    };
    const stop = listen((table) => {
      if (table === null || latest.current.tables.includes(table)) soon();
    }, connects);
    document.addEventListener("visibilitychange", soon);
    return () => {
      stop();
      document.removeEventListener("visibilitychange", soon);
      window.clearTimeout(settling);
    };
  }, [connects]);

  const interval = live ? liveEveryMs : everyMs;
  useEffect(() => {
    if (!interval) return;
    const id = window.setInterval(() => {
      if (!document.hidden) latest.current.refresh();
    }, interval);
    return () => window.clearInterval(id);
  }, [interval]);
}
