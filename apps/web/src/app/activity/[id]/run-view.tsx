"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import type { ActivityRow, AgentEvent } from "@/lib/api";
import { followRun } from "@/lib/follow-run";
import { triggerLabel } from "@/lib/format";
import { cleanText, runErrorText, stepLabel } from "@/lib/humanize";
import { costText, runLine } from "@/lib/lists";
import { Back } from "@/components/back";
import { useShell } from "@/components/shell/shell-context";
import { Title } from "@/components/title";
import { When } from "@/components/when";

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
  return new Date(iso).toLocaleTimeString("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
  });
}

function Step({ event }: { event: AgentEvent }) {
  const refused = event.kind === "tool_result" && event.payload?.status === "error";
  const { title, detail } = describe(event);
  const mark = event.kind === "error" ? "bad" : refused || event.kind === "tool_call" ? "next" : "done";
  const spent = [
    event.latency_ms != null ? `${event.latency_ms} ms` : null,
    event.input_tokens != null && event.output_tokens != null
      ? `${(event.input_tokens + event.output_tokens).toLocaleString("en-US")} tokens`
      : null,
    event.cost_usd != null ? `$${Number(event.cost_usd).toFixed(6)}` : null,
  ].filter(Boolean);

  return (
    <li className="step">
      <time>{timeOf(event.created_at)}</time>
      <i className={`mark ${mark}`} />
      <div>
        <h3>
          {title}
          {refused && ", not done"}
          {event.kind === "tool_call" && ", started"}
        </h3>
        {detail && <p>{detail}</p>}
        {spent.length > 0 && <small>{spent.join(" · ")}</small>}
      </div>
    </li>
  );
}

export function RunView({ run, ids }: { run: ActivityRow; ids: string[] }) {
  const router = useRouter();
  const { summary } = useShell();
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [lost, setLost] = useState(false);
  const running = run.status === "running";

  useEffect(() => {
    const stop = new AbortController();
    followRun(run.id, {
      signal: stop.signal,
      onEvent: (event) => setEvents((prev) => [...prev, event].sort((a, b) => a.seq - b.seq)),
      onConnected: (connected) => setLost(!connected),
    })
      .then((ended) => {
        // What is above was rendered while it ran.
        if (running && ended.status !== "running") router.refresh();
      })
      .catch(() => {
        if (!stop.signal.aborted) setLost(true);
      });
    return () => {
      stop.abort();
      setEvents([]); // the next effect's stream starts from the first step
    };
  }, [run.id, running, router]);

  const { name, what } = runLine(run);
  return (
    <>
      <Back href="/activity" label="Activity" ids={ids} id={run.id} noun="run" />

      <div className="who">
        <div>
          <Title>{name}</Title>
          <p className="say">
            {triggerLabel(run.trigger_type)}
            {summary && (
              <>
                , <When iso={run.started_at} now={summary.now} inline />
              </>
            )}
          </p>
        </div>
        <span className="big">{costText(run.cost_usd)}</span>
      </div>

      <div className="two">
        <div>
          <div className="panel">
            <h2>{run.status === "failed" ? "It failed" : running ? "At work" : "What came of it"}</h2>
            <p>{what}</p>
          </div>
          <h2 className="group">
            Steps
            {running && <span role="status">{lost ? "Reconnecting" : "Live"}</span>}
          </h2>
          {events.length ? (
            <ol className="steps">
              {events.map((event) => (
                <Step key={event.id} event={event} />
              ))}
            </ol>
          ) : (
            <div className="empty">
              <p>{running ? "Steps appear here as the agent takes them." : "No steps were recorded."}</p>
            </div>
          )}
        </div>
        <aside className="notes">
          {run.thread_id && (
            <div>
              <h3>The client</h3>
              <p>
                <Link href={`/clients/${run.thread_id}`}>Open {name}</Link>
              </p>
            </div>
          )}
          {!run.thread_id && run.opportunity_id && (
            <div>
              <h3>The lead</h3>
              <p>
                <Link href={`/leads/${run.opportunity_id}`}>Open the posting</Link>
              </p>
            </div>
          )}
        </aside>
      </div>
    </>
  );
}
