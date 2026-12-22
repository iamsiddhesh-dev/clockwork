"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { AgentEvent, AgentRun } from "./api";
import { followResult } from "./follow-run";
import { cleanText, runErrorText } from "./humanize";

/** How long a screen waits for a run before pointing at where it will land. */
const WAIT_MS = 180_000;

export type Work = {
  /** Follow the run a `202` named, showing on the way why it is being retried. */
  follow: <T>(
    runId: string,
    onEvent?: (event: AgentEvent) => void,
  ) => Promise<{ run: AgentRun; result: T | null }>;
  /** Change the line shown for this piece of work. */
  say: (line: string) => void;
  /** Aborted when the screen is left. */
  signal: AbortSignal | undefined;
};

/**
 * Background work a screen has under way, each piece with its own line of
 * progress, so waiting for one leaves the rest of the screen usable. Leaving
 * the screen stops the following; the work goes on without it, and asking for
 * it again while it runs follows the same run.
 */
export function useWork(onError: (message: string) => void) {
  const [working, setWorking] = useState<Record<string, string>>({});

  const leaving = useRef<AbortController | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    leaving.current = controller;
    return () => controller.abort();
  }, []);

  const track = useCallback(
    async (key: string, line: string, work: (work: Work) => Promise<void>) => {
      const signal = leaving.current?.signal;
      const say = (next: string) => setWorking((prev) => ({ ...prev, [key]: next }));
      say(line);
      // What the run said when it stopped to wait for a model, which can be
      // hours: a better thing to show than "still working on it".
      let waiting: string | undefined;
      try {
        await work({
          say,
          signal,
          follow: async <T,>(runId: string, onEvent?: (event: AgentEvent) => void) => {
            const followed = await followResult<T>(runId, {
              signal,
              giveUpAfterMs: WAIT_MS,
              onEvent: (event) => {
                const wait = event.payload?.waiting;
                if (typeof wait === "string") say((waiting = wait));
                else if (event.kind === "error") say(runErrorText(event.rationale));
                else onEvent?.(event);
              },
            });
            return { ...followed, run: { ...followed.run, waiting } };
          },
        });
      } catch (err) {
        if (!signal?.aborted) onError((err as Error).message);
      } finally {
        setWorking((prev) => {
          const rest = { ...prev };
          delete rest[key];
          return rest;
        });
      }
    },
    [onError],
  );

  return { working, track };
}

/** What to say about a run that did not finish well, or has not finished:
 *  null for one that did, which the screen words itself. */
export function unfinished(
  run: AgentRun & { waiting?: string },
  words: { failed: string; waiting: string },
): { failed: boolean; text: string } | null {
  if (run.status === "failed") {
    return { failed: true, text: `${words.failed} ${runErrorText(run.error)}` };
  }
  if (run.status === "running") return { failed: false, text: run.waiting ?? words.waiting };
  return null;
}

/** A finished run's own words. */
export function outcomeOf(run: AgentRun): string {
  return cleanText(run.outcome);
}
