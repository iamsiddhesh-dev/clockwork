import Link from "next/link";
import { api } from "@/lib/api";
import { triggerLabel } from "@/lib/format";
import { requireToken } from "@/lib/account-server";
import { ApiDown, Empty, PageHead } from "@/components/ui";
import { Pager } from "@/components/pager";
import { LiveRefresh } from "@/components/live-refresh";
import { offsetFor, PAGE_SIZE, pageFrom } from "@/lib/paging";
import { cleanText, runErrorText } from "@/lib/humanize";
import { LocalTime } from "@/components/local-time";
import { DeadJobs } from "./dead-jobs";

export const dynamic = "force-dynamic";

export const metadata = { title: "Activity" };

const STATUS_TONE: Record<string, string> = {
  running: "var(--warn)",
  completed: "var(--ok)",
  failed: "var(--bad)",
};

export default async function RunsPage({ searchParams }: PageProps<"/runs">) {
  const token = await requireToken();
  const page = pageFrom(await searchParams);
  const [result, dead] = await Promise.all([
    api.listRuns(token, { limit: PAGE_SIZE, offset: offsetFor(page) }).catch(() => null),
    // Only on the first page, and never in the way of the runs themselves.
    page === 1 ? api.listDeadJobs(token).catch(() => null) : null,
  ]);
  if (!result) return <ApiDown what="Runs" />;

  const { items: runs, total } = result;
  // Deliberately scoped to this page and labelled as such. Summing what
  // is in hand and calling it the total would quietly under-report the
  // moment there is a second page -- and cost is the number this project
  // is least entitled to be loose about.
  const spend = runs.reduce((sum, run) => sum + Number(run.total_cost_usd ?? 0), 0);

  return (
    <>
      <LiveRefresh tables={["agent_run"]} />
      <PageHead
        kicker="What the agent did, what came of it and what it cost."
        title="Activity"
        aside={
          <p
            className="cw-mono"
            style={{
              margin: 0,
              fontSize: 11,
              lineHeight: 1.6,
              color: "var(--quiet)",
              textAlign: "right",
            }}
          >
            {total} run{total === 1 ? "" : "s"}
            <br />${spend.toFixed(4)} on this page
          </p>
        }
      />

      {dead && dead.items.length > 0 && <DeadJobs jobs={dead.items} total={dead.total} />}

      {runs.length === 0 ? (
        <Empty title="Nothing has run yet">Every step of every run lands here.</Empty>
      ) : (
        <div className="cw-card" style={{ overflow: "hidden" }}>
          {runs.map((run, index) => (
            <Link
              key={run.id}
              href={`/runs/${run.id}`}
              style={{
                display: "block",
                padding: "17px 20px",
                borderBottom: index === runs.length - 1 ? "none" : "1px solid var(--rim)",
                transition: "background var(--t)",
              }}
            >
              <div className="cw-row" style={{ gap: 10 }}>
                <span style={{ fontSize: 13.5, fontWeight: 600 }}>
                  {triggerLabel(run.trigger_type)}
                </span>
                <span
                  className="cw-mono"
                  style={{
                    marginLeft: "auto",
                    fontSize: 11,
                    color: STATUS_TONE[run.status] ?? "var(--quiet)",
                  }}
                >
                  {run.status}
                </span>
              </div>
              <p
                style={{
                  margin: "6px 0 0",
                  fontSize: 13,
                  lineHeight: 1.45,
                  color: run.error ? "var(--bad)" : "var(--dim)",
                  display: "-webkit-box",
                  WebkitLineClamp: 2,
                  WebkitBoxOrient: "vertical",
                  overflow: "hidden",
                }}
              >
                {run.error ? runErrorText(run.error) : cleanText(run.outcome) || "—"}
              </p>
              <p
                className="cw-mono"
                style={{ margin: "8px 0 0", fontSize: 11, color: "var(--quiet)" }}
              >
                <LocalTime iso={run.started_at} /> · ${Number(run.total_cost_usd ?? 0).toFixed(4)}
              </p>
            </Link>
          ))}
        </div>
      )}

      <Pager
        page={page}
        pageSize={PAGE_SIZE}
        total={total}
        noun="run"
        basePath="/runs"
      />
    </>
  );
}
