/**
 * Following a run to its end.
 *
 * Slow work answers `202` with a `run_id` and goes on in the background.
 * `followRun` reads that run's event stream (GET /runs/{id}/events): each
 * step as it happens, then the finished run, which ends the stream. The api
 * closes a stream after a while even if the run is still going, and networks
 * drop them, so a stream that ends without the run is opened again.
 *
 * The stream is read with fetch, not EventSource, so the token goes in a
 * header rather than the url.
 *
 * A run's outcome is one line. What a screen needs beyond it (what each job
 * board returned, a suggested profile) is on the run's last step, and
 * `followResult` picks it off the same stream.
 */

import { accessToken } from "./account";
import { api, ApiError, type AgentEvent, type AgentRun } from "./api";

/** Wait before opening the next stream. */
const REOPEN_MS = 1000;

type Options = {
  signal?: AbortSignal;
  /** Every step once, in the order it arrives, across reconnects. */
  onEvent?: (event: AgentEvent) => void;
  /** Whether a stream is open right now. */
  onConnected?: (connected: boolean) => void;
  /** Stop after this long, answering with the run as it is, still running. */
  giveUpAfterMs?: number;
};

export async function followRun(runId: string, options: Options = {}): Promise<AgentRun> {
  const { signal, onEvent, onConnected, giveUpAfterMs = Infinity } = options;
  const seen = new Set<string>();
  const deadline = Date.now() + giveUpAfterMs;

  for (;;) {
    signal?.throwIfAborted();
    const left = deadline - Date.now();
    const limits = [
      ...(signal ? [signal] : []),
      ...(Number.isFinite(left) ? [AbortSignal.timeout(Math.max(left, 0))] : []),
    ];
    try {
      const run = await readStream(runId, AbortSignal.any(limits), (event) => {
        if (seen.has(event.id)) return;
        seen.add(event.id);
        onEvent?.(event);
      }, onConnected);
      if (run) return run;
    } catch (err) {
      signal?.throwIfAborted();
      // Not there, or not ours: opening it again won't help.
      if (err instanceof ApiError && err.status >= 400 && err.status < 500) throw err;
    }
    onConnected?.(false);
    if (Date.now() >= deadline) return api.getRun(await accessToken(), runId);
    await new Promise((resolve) => setTimeout(resolve, REOPEN_MS));
  }
}

/** `followRun`, keeping what the job reported for the screen: the result on
 *  its latest step that has one. Null if the run gave none, because it failed,
 *  turned the request down, or is still going. */
export async function followResult<T>(
  runId: string,
  options: Options = {},
): Promise<{ run: AgentRun; result: T | null }> {
  let result: T | null = null;
  let seq = -Infinity;
  const run = await followRun(runId, {
    ...options,
    onEvent: (event) => {
      // Steps only: the agent's own tool results also carry a `result`.
      const found = event.kind === "decision" ? event.payload?.result : undefined;
      if (found !== undefined && event.seq > seq) {
        result = found as T;
        seq = event.seq;
      }
      options.onEvent?.(event);
    },
  });
  return { run, result };
}

/** One stream, until it closes. Returns the run if it finished. */
async function readStream(
  runId: string,
  signal: AbortSignal,
  onEvent: (event: AgentEvent) => void,
  onConnected?: (connected: boolean) => void,
): Promise<AgentRun | null> {
  const res = await api.streamRunEvents(await accessToken(), runId, signal);
  if (!res.ok || !res.body) throw new ApiError(res.status, `stream ${res.status}`);
  onConnected?.(true);
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return null;
    buffer += value;
    // Server-sent events are lines, and a blank line ends each event.
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() ?? "";
    for (const block of blocks) {
      const lines = block.split("\n");
      const data = lines
        .filter((line) => line.startsWith("data: "))
        .map((line) => line.slice(6))
        .join("\n");
      if (!data) continue;
      if (lines.includes("event: run")) return JSON.parse(data) as AgentRun;
      onEvent(JSON.parse(data) as AgentEvent);
    }
  }
}
