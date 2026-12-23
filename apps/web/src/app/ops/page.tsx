import { notFound } from "next/navigation";
import type { ReactNode } from "react";
import { api, ApiError, type Ops } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { ApiDown, Card, Metric, PageHead, SectionHead } from "@/components/ui";
import { LocalTime } from "@/components/local-time";

export const dynamic = "force-dynamic";

export const metadata = { title: "Operations" };

/** "340 ms", "12 s", "4.2 min", "3.1 h". A dash for nothing counted. */
function span(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 1) return `${Math.round(seconds * 1000)} ms`;
  if (seconds < 90) return `${seconds < 10 ? seconds.toFixed(1) : Math.round(seconds)} s`;
  if (seconds < 90 * 60) return `${(seconds / 60).toFixed(1)} min`;
  if (seconds < 48 * 3600) return `${(seconds / 3600).toFixed(1)} h`;
  return `${(seconds / 86400).toFixed(1)} d`;
}

function percent(part: number | null): string {
  return part === null ? "—" : `${(part * 100).toFixed(part > 0 && part < 0.1 ? 1 : 0)}%`;
}

const count = (n: number) => n.toLocaleString("en-US");

/** A table that scrolls inside its card on a narrow screen. The first column
 *  names the row; the rest are figures, set right. */
function Table({ head, rows, empty }: { head: string[]; rows: ReactNode[][]; empty: string }) {
  if (rows.length === 0) {
    return <p style={{ margin: "14px 0 0", fontSize: 13, color: "var(--quiet)" }}>{empty}</p>;
  }
  const cell = (first: boolean) => ({
    padding: "9px 0 9px",
    paddingLeft: first ? 0 : 18,
    textAlign: first ? ("left" as const) : ("right" as const),
    borderTop: "1px solid var(--rim)",
    whiteSpace: "nowrap" as const,
  });
  return (
    <div style={{ overflowX: "auto", marginTop: 14 }}>
      <table
        className="cw-mono"
        style={{ width: "100%", borderCollapse: "collapse", fontSize: 12 }}
      >
        <thead>
          <tr>
            {head.map((name, i) => (
              <th
                key={name}
                scope="col"
                style={{ ...cell(i === 0), borderTop: "none", fontWeight: 400, color: "var(--quiet)" }}
              >
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, r) => (
            <tr key={r}>
              {row.map((value, i) => (
                <td key={i} style={{ ...cell(i === 0), fontVariantNumeric: "tabular-nums" }}>
                  {value}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Section({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <Card style={{ marginTop: 16 }}>
      <SectionHead
        title={title}
        action={
          note ? (
            <span className="cw-mono" style={{ fontSize: 11, color: "var(--quiet)" }}>
              {note}
            </span>
          ) : undefined
        }
      />
      {children}
    </Card>
  );
}

function Tiles({ ops }: { ops: Ops }) {
  const sum = (key: "due" | "later" | "running" | "dead") =>
    ops.queue.reduce((total, line) => total + line[key], 0);
  const clicks = ops.lag.find((line) => line.waiting);
  const limited = ops.calls.reduce((total, line) => total + line.limited, 0);
  const sent = ops.calls.reduce(
    (total, line) => total + line.served + line.limited + line.failed,
    0,
  );
  const dead = sum("dead");
  const { window, approvals } = ops;
  return (
    <div className="cw-grid-auto">
      <Metric
        label="Waiting now"
        value={count(sum("due"))}
        note={`${count(sum("running"))} running · ${count(sum("later"))} backing off`}
      />
      <Metric
        label="Pickup, p95"
        value={span(clicks?.p95)}
        note={
          clicks
            ? `p50 ${span(clicks.p50)} · ${count(clicks.n)} watched jobs, ${window.lag_days} days`
            : `no watched jobs in ${window.lag_days} days`
        }
      />
      <Metric
        label="Rate limited"
        value={percent(sent ? limited / sent : null)}
        note={`${count(limited)} of ${count(sent)} model calls, ${window.call_hours} h`}
      />
      <Metric
        label="Time to decide, p50"
        value={span(approvals.decide_p50)}
        note={`p95 ${span(approvals.decide_p95)} · ${count(approvals.decided)} decided, ${window.approval_days} days`}
      />
      <Metric
        label={dead ? "Dead jobs — need a look" : "Dead jobs"}
        value={count(dead)}
        color={dead ? "var(--bad)" : undefined}
        note={`${count(ops.leases_expired)} leases ran out, ${window.call_hours} h`}
      />
    </div>
  );
}

export default async function OpsPage() {
  const token = await requireToken();
  let ops: Ops;
  try {
    ops = await api.ops(token);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) notFound();
    return <ApiDown what="Operations" />;
  }
  const { window, approvals } = ops;

  return (
    <>
      <PageHead kicker="How the service is doing. Only you, the owner, can see this page." title="Operations" />
      <Tiles ops={ops} />

      <Section title="Model calls" note={`last ${window.call_hours} hours`}>
        <Table
          head={["model", "served", "share", "429", "429 rate", "failed", "no room"]}
          empty="No model has been asked."
          rows={ops.calls.map((line) => [
            line.budget,
            count(line.served),
            percent(line.served_share),
            count(line.limited),
            percent(line.limited_rate),
            count(line.failed),
            count(line.skipped),
          ])}
        />
      </Section>

      <Section title="Left of today's allowance" note="as the gateway counts it">
        <Table
          head={["allowance", "requests left", "tokens left", "paused until"]}
          empty="Nothing has been spent yet."
          rows={ops.allowances.map((line) => [
            line.budget,
            line.requests_day
              ? `${count(line.requests_day.left)} of ${count(line.requests_day.capacity)}`
              : "not stated",
            line.tokens_day
              ? `${count(line.tokens_day.left)} of ${count(line.tokens_day.capacity)}`
              : "not stated",
            line.paused_until ? <LocalTime iso={line.paused_until} /> : "—",
          ])}
        />
      </Section>

      <Section title="Used today" note="from the ledger, UTC day">
        <Table
          head={["model", "requests", "tokens"]}
          empty="No calls today."
          rows={ops.spent_today.map((line) => [
            line.model_id,
            count(line.requests),
            count(line.tokens),
          ])}
        />
      </Section>

      <Section title="Queue" note="not finished, and dead">
        <Table
          head={["kind", "due", "backing off", "running", "dead", "oldest due"]}
          empty="Nothing queued, running or dead."
          rows={ops.queue.map((line) => [
            line.kind,
            count(line.due),
            count(line.later),
            count(line.running),
            count(line.dead),
            span(line.oldest_seconds),
          ])}
        />
      </Section>

      <Section title="Pickup time" note={`first attempts, ${window.lag_days} days`}>
        <Table
          head={["who is waiting", "jobs", "p50", "p95"]}
          empty="No job has been picked up."
          rows={ops.lag.map((line) => [
            line.waiting ? "someone at a screen" : "nobody",
            count(line.n),
            span(line.p50),
            span(line.p95),
          ])}
        />
      </Section>

      {ops.dead.length > 0 && (
        <Section title="Latest dead jobs" note="the error's type only">
          <Table
            head={["kind", "error", "attempts", "gave up", "job"]}
            empty=""
            rows={ops.dead.map((job) => [
              job.kind,
              job.error ?? "—",
              count(job.attempts),
              job.finished_at ? <LocalTime iso={job.finished_at} /> : "—",
              // In full, to search the logs for.
              job.id,
            ])}
          />
        </Section>
      )}

      <Section title="Approvals" note={`${window.approval_days} days`}>
        <Table
          head={["from", "count", "p50", "p95"]}
          empty=""
          rows={[
            [
              "draft to decision",
              count(approvals.decided),
              span(approvals.decide_p50),
              span(approvals.decide_p95),
            ],
            [
              "decision to sent",
              count(approvals.sent),
              span(approvals.send_p50),
              span(approvals.send_p95),
            ],
          ]}
        />
        <p style={{ margin: "14px 0 0", fontSize: 13, color: "var(--quiet)" }}>
          {approvals.pending
            ? `${count(approvals.pending)} waiting for a decision, the oldest for ${span(approvals.oldest_pending_seconds)}.`
            : "Nothing is waiting for a decision."}
        </p>
      </Section>
    </>
  );
}
