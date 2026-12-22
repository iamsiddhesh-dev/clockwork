"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, type Job } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { runErrorText } from "@/lib/humanize";
import { LocalTime } from "@/components/local-time";

const KIND_LABEL: Record<string, string> = {
  scheduled_run: "Scheduled check-in",
  payment_check: "Payment check",
  chase_invoice: "Payment reminder",
  deliver_letter: "Sending an approved message",
  sync_sources: "Fetching leads",
  verify_links: "Checking links",
  score_opportunities: "Scoring leads",
  import_profile: "Reading your GitHub and portfolio",
  draft_pitch: "Drafting a pitch",
  draft_quote: "Drafting a quote",
  run_agent: "Reading a message",
};

/**
 * The dead letter list: background work that failed for good or ran out of
 * attempts. Retrying sends a job back to the queue, where the worker picks it
 * up within a minute; its run then shows in the list below.
 */
export function DeadJobs({ jobs, total }: { jobs: Job[]; total: number }) {
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [retried, setRetried] = useState<Set<string>>(new Set());

  async function retry(job: Job) {
    setBusy(job.id);
    setError(null);
    try {
      await api.retryJob(await accessToken(), job.id);
      setRetried((done) => new Set(done).add(job.id));
      router.refresh();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="cw-card" style={{ overflow: "hidden", marginBottom: 18 }}>
      <header style={{ padding: "14px 20px", borderBottom: "1px solid var(--rim)" }}>
        <span style={{ fontSize: 13.5, fontWeight: 600 }}>Needs a retry</span>
        <span className="cw-mono" style={{ marginLeft: 10, fontSize: 11, color: "var(--bad)" }}>
          {total} stopped
        </span>
        {error && (
          <p style={{ margin: "6px 0 0", fontSize: 12.5, color: "var(--bad)" }}>{error}</p>
        )}
      </header>
      {jobs.map((job, index) => (
        <div
          key={job.id}
          className="cw-row"
          style={{
            gap: 14,
            padding: "14px 20px",
            borderBottom: index === jobs.length - 1 ? "none" : "1px solid var(--rim)",
          }}
        >
          <div style={{ minWidth: 0, flex: 1 }}>
            <span style={{ fontSize: 13.5, fontWeight: 600 }}>
              {KIND_LABEL[job.kind] ?? job.kind}
            </span>
            <p style={{ margin: "4px 0 0", fontSize: 13, color: "var(--dim)" }}>
              {runErrorText(job.last_error)}
            </p>
            <p className="cw-mono" style={{ margin: "6px 0 0", fontSize: 11, color: "var(--quiet)" }}>
              {job.attempts} attempt{job.attempts === 1 ? "" : "s"}
              {job.finished_at && (
                <>
                  {" · gave up "}
                  <LocalTime iso={job.finished_at} />
                </>
              )}
            </p>
          </div>
          <button
            className="cw-btn"
            disabled={busy !== null || retried.has(job.id)}
            onClick={() => retry(job)}
          >
            {busy === job.id ? "Queuing…" : retried.has(job.id) ? "Queued" : "Retry"}
          </button>
        </div>
      ))}
    </section>
  );
}
