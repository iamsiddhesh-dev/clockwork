"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, type Activity, type Job } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { runErrorText } from "@/lib/humanize";
import { costText, jobName, runLine } from "@/lib/lists";
import { howMany } from "@/lib/words";
import { Group, Line, Lines } from "@/components/lines";
import { LiveRefresh } from "@/components/live-refresh";
import { useShell } from "@/components/shell/shell-context";
import { useToasts } from "@/components/shell/toasts";
import { Title } from "@/components/title";
import { When } from "@/components/when";

export function ActivityView({ activity, dead }: { activity: Activity; dead: Job[] }) {
  const { rows, recent, total, now } = activity;
  const { summary } = useShell();

  const title = !total
    ? dead.length
      ? `${howMany(dead.length, "job")} gave up`
      : "Nothing has run yet"
    : recent
      ? `${howMany(recent, "job")} since yesterday`
      : "Nothing since yesterday";

  return (
    <>
      <LiveRefresh tables={["agent_run"]} />
      <header className="head">
        <div>
          <Title>{title}</Title>
          <p className="say">What the agent did, what came of it and what it cost.</p>
        </div>
        {summary?.owner && (
          <Link className="btn" href="/activity/operations">
            Operations
          </Link>
        )}
      </header>
      <Lines>
        {dead.length > 0 && <Group title="Gave up" />}
        {dead.map((job) => (
          <DeadJob key={job.id} job={job} now={now} />
        ))}
        {rows.length > 0 && <Group title="Newest first" />}
        {rows.map((run) => {
          const { mark, name, what } = runLine(run);
          return (
            <Line
              key={run.id}
              id={run.id}
              mark={mark}
              name={name}
              what={what}
              amount={costText(run.cost_usd)}
              when={<When iso={run.started_at} now={now} />}
              href={`/activity/${run.id}`}
              about={run.thread_id}
            />
          );
        })}
      </Lines>
      {total === 0 && dead.length === 0 && (
        <div className="empty">
          <p>Every job the agent does lands here, with what it cost.</p>
        </div>
      )}
    </>
  );
}

/** A job that failed for good. Retrying sends it back to the queue, and its
 *  run then shows below. */
function DeadJob({ job, now }: { job: Job; now: string }) {
  const router = useRouter();
  const { refreshSummary } = useShell();
  const { show } = useToasts();
  const [state, setState] = useState<"ready" | "asking" | "queued">("ready");

  async function retry() {
    setState("asking");
    try {
      await api.retryJob(await accessToken(), job.id);
      setState("queued");
    } catch (err) {
      setState("ready");
      show({ id: job.id, mark: "bad", text: (err as Error).message, ms: 9000 });
    }
    router.refresh();
    refreshSummary();
  }

  return (
    <div className="line gave-up" data-line={job.id}>
      <i className="mark bad" />
      <strong>{jobName(job.kind)}</strong>
      <span className="what" title={runErrorText(job.last_error)}>
        {runErrorText(job.last_error)}
      </span>
      <span className="amount">
        <button type="button" className="btn" disabled={state !== "ready"} onClick={() => void retry()}>
          {state === "queued" ? "Queued" : "Retry"}
        </button>
      </span>
      <span className="when">
        <When iso={job.finished_at} now={now} />
      </span>
    </div>
  );
}
