"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import type { AgentEvent } from "@/lib/api";
import { followRun } from "@/lib/follow-run";
import { Empty } from "@/components/ui";
import { cleanText, runErrorText, stepLabel } from "@/lib/humanize";

const KIND: Record<string, { dot: string; label: string; weight: number }> = {
  model_call: { dot: "var(--quiet)", label: "AI model", weight: 500 },
  tool_call: { dot: "var(--blue)", label: "started", weight: 600 },
  tool_result: { dot: "var(--ok)", label: "done", weight: 500 },
  decision: { dot: "var(--orange)", label: "Step", weight: 600 },
  error: { dot: "var(--bad)", label: "Problem", weight: 600 },
};

/** "writer model · openai/gpt-oss-20b" -> "Writer model (gpt-oss-20b)".
 * More than one is listed when an answer had to be asked for again. */
function modelLine(rationale: string | null): string | null {
  const match = rationale?.match(
    /^(\w+) model · (cached )?([\w./:-]+(?:, [\w./:-]+)*)(?: · passed over (.+))?$/,
  );
  if (!match) return null;
  const [, role, cached, served, passed] = match;
  const short = (id: string) => id.slice(id.lastIndexOf("/") + 1);
  const models = served.split(", ").map(short).join(", ");
  const line = `${role.charAt(0).toUpperCase()}${role.slice(1)} model (${models})`;
  if (cached) return `${line} · answered before, no request made`;
  if (!passed) return line;
  // "groq/openai/gpt-oss-20b (day's requests used up); gemini/…"
  return `${line} · after ${passed.split("; ").map(short).join(", ")}`;
}

function describe(event: AgentEvent): { title: string; detail: string | null } {
  if (event.kind === "model_call") {
    // A step of the agent's own loop, rather than something a tool asked for.
    const fallback = event.payload?.step === undefined ? "Wrote text" : "Decided what to do next";
    return { title: stepLabel(event.tool_name, fallback), detail: modelLine(event.rationale) };
  }
  if (event.kind === "error") {
    return { title: "Problem", detail: runErrorText(event.rationale ?? String(event.payload?.error ?? "")) };
  }
  if (event.kind === "decision") {
    const text = event.rationale === "Agent invocation completed." ? "Finished." : cleanText(event.rationale);
    return { title: event.tool_name ? stepLabel(event.tool_name) : "Step", detail: text || null };
  }
  return { title: stepLabel(event.tool_name), detail: cleanText(event.rationale) || null };
}

function timeOf(iso: string) {
  return new Date(iso).toLocaleTimeString("en-US", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

const REFUSED = { dot: "var(--warn)", label: "not done", weight: 500 };

function Event({ event, last }: { event: AgentEvent; last: boolean }) {
  const refused = event.kind === "tool_result" && event.payload?.status === "error";
  const kind = refused ? REFUSED : KIND[event.kind] ?? { dot: "var(--quiet)", label: "Step", weight: 500 };
  const { title, detail } = describe(event);
  const showKind = event.kind === "tool_call" || event.kind === "tool_result" || event.kind === "model_call";

  return (
    <li style={{ display: "grid", gridTemplateColumns: "74px 20px minmax(0, 1fr)", paddingBottom: 24 }}>
      <span
        className="cw-mono"
        style={{ fontSize: 11, lineHeight: 1.4, color: "var(--quiet)", paddingTop: 1 }}
      >
        {timeOf(event.created_at)}
      </span>

      {/* The rail: a dot per event, joined by a hairline. The last event
          gets no tail, so the timeline visibly ends rather than trailing
          off into the padding. */}
      <span style={{ position: "relative", display: "block" }}>
        {!last && (
          <span
            style={{
              position: "absolute",
              left: 3,
              top: 15,
              bottom: -24,
              width: 1,
              background: "var(--rim)",
            }}
          />
        )}
        <span
          style={{
            position: "absolute",
            left: 0,
            top: 3,
            width: 7,
            height: 7,
            borderRadius: "50%",
            background: kind.dot,
          }}
        />
      </span>

      <div style={{ minWidth: 0 }}>
        <div style={{ fontSize: 13.5, fontWeight: kind.weight, lineHeight: 1.4 }}>
          {title}
          {showKind && (
            <span className="cw-mono" style={{ marginLeft: 8, fontSize: 11, color: "var(--quiet)" }}>
              {kind.label}
            </span>
          )}
        </div>

        {detail && (
          <p style={{ margin: "5px 0 0", fontSize: 13, lineHeight: 1.55, color: "var(--dim)", whiteSpace: "pre-wrap" }}>
            {detail}
          </p>
        )}

        {(event.latency_ms != null || event.cost_usd != null) && (
          <div
            className="cw-mono"
            style={{ marginTop: 7, fontSize: 11, color: "var(--quiet)" }}
          >
            {[
              event.latency_ms != null ? `${event.latency_ms}ms` : null,
              event.cost_usd != null ? `$${event.cost_usd.toFixed(6)}` : null,
              event.input_tokens != null && event.output_tokens != null
                ? `${(event.input_tokens + event.output_tokens).toLocaleString("en-US")} tokens`
                : null,
            ]
              .filter(Boolean)
              .join(" · ")}
          </div>
        )}
      </div>
    </li>
  );
}

export function RunTrace({ runId, initialStatus }: { runId: string; initialStatus: string }) {
  const router = useRouter();
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [status, setStatus] = useState(initialStatus);
  const [connectionError, setConnectionError] = useState(false);

  useEffect(() => {
    const stop = new AbortController();
    followRun(runId, {
      signal: stop.signal,
      onEvent: (event) => setEvents((prev) => [...prev, event].sort((a, b) => a.seq - b.seq)),
      onConnected: (connected) => setConnectionError(!connected),
    })
      .then((run) => {
        setStatus(run.status);
        // The outcome and the cost above were rendered while it ran.
        if (initialStatus === "running") router.refresh();
      })
      .catch(() => {
        if (!stop.signal.aborted) setConnectionError(true);
      });
    return () => {
      stop.abort();
      setEvents([]); // the next effect's stream starts from the first step
    };
  }, [runId, initialStatus, router]);

  const tone =
    status === "running" ? "var(--warn)" : status === "failed" ? "var(--bad)" : "var(--ok)";

  return (
    <div className="cw-card" style={{ padding: 24 }}>
      <div className="cw-row" style={{ gap: 9 }}>
        <span
          className={`cw-dot ${status === "running" ? "cw-dot-live" : ""}`}
          style={{ background: tone }}
        />
        <span
          className="cw-mono"
          style={{
            fontSize: 11,
            letterSpacing: "0.14em",
            textTransform: "uppercase",
            color: "var(--dim)",
          }}
        >
          {status === "running" ? "live" : status}
          {events.length > 0 ? ` · ${events.length} steps` : ""}
        </span>
        {connectionError && status === "running" && (
          <span className="cw-mono" style={{ fontSize: 11, color: "var(--warn)" }}>
            stream reconnecting
          </span>
        )}
      </div>

      {events.length === 0 ? (
        <div style={{ marginTop: 20 }}>
          <Empty title={status === "running" ? "Waiting for events" : "No events recorded"}>
            {status === "running"
              ? "The stream is open. Steps appear here as the agent takes them."
              : "This run finished without recording any steps."}
          </Empty>
        </div>
      ) : (
        <ol style={{ listStyle: "none", margin: "24px 0 0", padding: 0 }}>
          {events.map((event, index) => (
            <Event key={event.id} event={event} last={index === events.length - 1} />
          ))}
        </ol>
      )}
    </div>
  );
}
