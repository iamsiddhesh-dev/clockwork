import Link from "next/link";
import { notFound } from "next/navigation";
import { ApiDown } from "@/components/api-down";
import { Group, Line, type LineMark } from "@/components/lines";
import { LocalTime } from "@/components/local-time";
import { requireToken } from "@/lib/account-server";
import { api, ApiError, type Ops } from "@/lib/api";
import { howMany } from "@/lib/words";

export const dynamic = "force-dynamic";

export const metadata = { title: "Operations" };

/** "340 ms", "12 s", "4.2 min", "3.1 h". A dash for nothing counted. */
function span(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "–";
  if (seconds < 1) return `${Math.round(seconds * 1000)} ms`;
  if (seconds < 90) return `${seconds < 10 ? seconds.toFixed(1) : Math.round(seconds)} s`;
  if (seconds < 90 * 60) return `${(seconds / 60).toFixed(1)} min`;
  if (seconds < 48 * 3600) return `${(seconds / 3600).toFixed(1)} h`;
  return `${(seconds / 86400).toFixed(1)} d`;
}

function percent(part: number | null): string {
  return part === null ? "–" : `${(part * 100).toFixed(part > 0 && part < 0.1 ? 1 : 0)}%`;
}

const count = (n: number) => n.toLocaleString("en-US");
const words = (kind: string) => kind.replaceAll("_", " ");
const of = (n: number, one: string) => `${count(n)} ${n === 1 ? one : `${one}s`}`;

/** One row of figures. */
function Figure({
  id,
  mark = "done",
  name,
  what,
  amount,
  when,
}: {
  id: string;
  mark?: LineMark;
  name: React.ReactNode;
  what?: React.ReactNode;
  amount?: React.ReactNode;
  when?: React.ReactNode;
}) {
  return <Line id={id} mark={mark} name={name} what={what} amount={amount} when={when} />;
}

/** A heading, with what the right-hand column holds. */
function Head({ title, column }: { title: string; column?: string }) {
  return <Group title={title}>{column && <span>{column}</span>}</Group>;
}

function Queue({ ops }: { ops: Ops }) {
  const sum = (key: "due" | "later" | "running") => ops.queue.reduce((total, line) => total + line[key], 0);
  return (
    <>
      <Head title="Queue" column="slowest 5%" />
      {ops.lag.map((line) => (
        <Figure
          key={String(line.waiting)}
          id={`lag-${line.waiting}`}
          name={line.waiting ? "Someone waiting" : "In the background"}
          what={line.n ? `Half start within ${span(line.p50)}` : "No job has been picked up"}
          amount={of(line.n, "job")}
          when={span(line.p95)}
        />
      ))}
      <Figure
        id="now"
        mark="agent"
        name="Right now"
        what={`${count(sum("running"))} running, ${count(sum("later"))} trying again later, ${of(ops.leases_expired, "lease")} ran out`}
        amount={`${count(sum("due"))} waiting`}
      />
      {ops.queue.map((line) => (
        <Figure
          key={line.kind}
          id={`queue-${line.kind}`}
          mark={line.dead ? "bad" : "next"}
          name={words(line.kind)}
          what={`${count(line.due)} due, ${count(line.later)} later, ${count(line.running)} running, ${count(line.dead)} dead`}
          when={span(line.oldest_seconds)}
        />
      ))}
    </>
  );
}

function Models({ ops }: { ops: Ops }) {
  const limited = ops.calls.reduce((total, line) => total + line.limited, 0);
  const sent = ops.calls.reduce((total, line) => total + line.served + line.limited + line.failed, 0);
  return (
    <>
      <Head title={`Models, last ${ops.window.call_hours} hours`} column="share" />
      {ops.calls.length === 0 && <p className="ops-none">No model has been asked.</p>}
      {ops.calls.map((line) => (
        <Figure
          key={line.budget}
          id={`calls-${line.budget}`}
          name={line.budget}
          what={`${count(line.limited)} over the limit (${percent(line.limited_rate)}), ${count(line.failed)} failed, ${count(line.skipped)} with no room`}
          amount={of(line.served, "call")}
          when={percent(line.served_share)}
        />
      ))}
      {sent > 0 && (
        <Figure
          id="turned-away"
          mark="next"
          name="Turned away"
          what={`${count(limited)} of ${count(sent)} calls hit a limit`}
          amount={percent(limited / sent)}
        />
      )}

      <Head title="Left of today’s allowance" />
      {ops.allowances.length === 0 && <p className="ops-none">Nothing has been spent yet.</p>}
      {ops.allowances.map((line) => (
        <Figure
          key={line.budget}
          id={`left-${line.budget}`}
          mark={line.paused_until ? "next" : "done"}
          name={line.budget}
          what={
            <>
              {line.requests_day
                ? `${count(line.requests_day.left)} of ${count(line.requests_day.capacity)} requests`
                : "requests not stated"}
              {", "}
              {line.tokens_day
                ? `${count(line.tokens_day.left)} of ${count(line.tokens_day.capacity)} tokens`
                : "tokens not stated"}
              {line.paused_until && (
                <>
                  , paused until <LocalTime iso={line.paused_until} />
                </>
              )}
            </>
          }
        />
      ))}

      <Head title="Used today" column="UTC day" />
      {ops.spent_today.length === 0 && <p className="ops-none">No calls today.</p>}
      {ops.spent_today.map((line) => (
        <Figure
          key={line.model_id}
          id={`spent-${line.model_id}`}
          name={line.model_id}
          what={`${count(line.tokens)} tokens`}
          amount={of(line.requests, "request")}
        />
      ))}
    </>
  );
}

function Approvals({ ops }: { ops: Ops }) {
  const { approvals, window } = ops;
  return (
    <>
      <Head title={`Approvals, last ${window.approval_days} days`} column="slowest 5%" />
      <Figure
        id="decide"
        name="Written to decided"
        what={`Half within ${span(approvals.decide_p50)}`}
        amount={of(approvals.decided, "letter")}
        when={span(approvals.decide_p95)}
      />
      <Figure
        id="send"
        name="Decided to sent"
        what={`Half within ${span(approvals.send_p50)}`}
        amount={of(approvals.sent, "letter")}
        when={span(approvals.send_p95)}
      />
      <Figure
        id="pending"
        mark={approvals.pending ? "you" : "next"}
        name="Waiting"
        what={
          approvals.pending
            ? `The oldest for ${span(approvals.oldest_pending_seconds)}`
            : "Nothing is waiting for a decision"
        }
        amount={of(approvals.pending, "letter")}
      />
    </>
  );
}

export default async function OperationsPage() {
  const token = await requireToken();
  let ops: Ops;
  try {
    ops = await api.ops(token);
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) notFound();
    return <ApiDown what="Operations" />;
  }
  const dead = ops.queue.reduce((total, line) => total + line.dead, 0);

  return (
    <div className="ops">
      <div className="back">
        <Link className="btn quiet" href="/activity">
          Activity
        </Link>
      </div>
      <header className="head">
        <div>
          <h1 className="title">
            {dead ? `${howMany(dead, "job")} ${dead === 1 ? "needs" : "need"} a look` : "Nothing needs a look"}
          </h1>
          <p className="say">How the service is doing. Only you, the owner, can see this page.</p>
        </div>
      </header>

      {ops.dead.length > 0 && <Head title="Gave up" column="latest" />}
      {ops.dead.map((job) => (
        <Figure
          key={job.id}
          id={job.id}
          mark="bad"
          name={words(job.kind)}
          // The id in full, to search the logs for.
          what={`${job.error ?? "No error recorded"}, ${of(job.attempts, "attempt")}, job ${job.id}`}
          when={job.finished_at ? <LocalTime iso={job.finished_at} /> : "–"}
        />
      ))}

      <Queue ops={ops} />
      <Models ops={ops} />
      <Approvals ops={ops} />
    </div>
  );
}
