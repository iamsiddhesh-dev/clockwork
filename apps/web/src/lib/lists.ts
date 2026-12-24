/** How the lists say where things stand. Used by server and client. */

import type { ActivityRow, ClientRow, ClientState, Opportunity } from "./api";
import type { LineMark } from "@/components/lines";
import { cleanText, runErrorText } from "./humanize";
import { firstName, letterKind } from "./words";

/** Waiting on the freelancer. The api takes these from Today's own list. */
export const NEEDS_YOU: ClientState[] = [
  "undelivered",
  "letter",
  "spam",
  "answer",
  "late",
  "to_invoice",
];
/** Nothing left to do. */
export const FINISHED: ClientState[] = ["paid", "lost"];

export function clientLine(
  row: ClientRow,
  now: string,
  day: (iso: string) => string,
): { mark: LineMark; what: string } {
  switch (row.state) {
    case "undelivered":
      return { mark: "bad", what: `${letterKind(row.action_type)} couldn’t be sent` };
    case "letter":
      return { mark: "you", what: `${letterKind(row.action_type, row.count)} is ready` };
    case "spam":
      return { mark: "you", what: "Looks like spam" };
    case "sending":
      return { mark: "held", what: `${letterKind(row.action_type)}, sending` };
    case "writing":
      return { mark: "agent", what: "The agent is writing" };
    case "answer":
      return { mark: "you", what: "Wrote to you" };
    case "late":
      return { mark: "you", what: `${row.about ?? "An invoice"} is late, and no reminder is set` };
    case "to_invoice":
      return { mark: "you", what: "Said yes, not invoiced yet" };
    case "owing": {
      if (!row.due_at) return { mark: "next", what: `${row.about} is not paid yet` };
      return new Date(row.due_at) < new Date(now)
        ? { mark: "next", what: `${row.about} is late, a check is set` }
        : { mark: "next", what: `${row.about} is due ${day(row.due_at)}` };
    }
    case "paid":
      return { mark: "done", what: "Paid in full" };
    case "lost":
      return { mark: "next", what: "Came to nothing" };
    case "quoted":
      return { mark: "next", what: "Quote sent, waiting for an answer" };
    case "waiting":
      return { mark: "next", what: `Waiting for ${firstName(row.name)}` };
    case "new":
      return { mark: "next", what: "Nothing said yet" };
  }
}

/** A posting's company and role. The boards give the company as the author;
 *  Hacker News gives a username, and leads with "Company | Role | …". */
export function leadName(lead: Pick<Opportunity, "title" | "author">): { name: string; job: string } {
  const title = cleanText(lead.title) || "Untitled posting";
  const author = lead.author?.trim() ?? "";
  if (title.includes("|")) {
    const [company, ...rest] = title.split("|").map((part) => part.trim());
    return { name: company || author || title, job: rest.join(", ") };
  }
  const [role, company] = title.split(" — ");
  if (company && company === author) return { name: company, job: role };
  return { name: author || title, job: author ? title : "" };
}

/** What a kind of background job is, when it was about nobody by name. */
const JOBS: Record<string, { name: string; job: string }> = {
  sync_sources: { name: "Job boards", job: "Looked for leads" },
  verify_links: { name: "Job boards", job: "Checked postings" },
  score_opportunities: { name: "Job boards", job: "Scored leads" },
  import_profile: { name: "Your profile", job: "Read your GitHub and portfolio" },
  draft_pitch: { name: "A lead", job: "Wrote a pitch" },
  draft_quote: { name: "A client", job: "Wrote a quote" },
  chase_invoice: { name: "A client", job: "Wrote a reminder" },
  payment_check: { name: "A client", job: "Checked for payment" },
  scheduled_run: { name: "A client", job: "Checked in" },
  intake_message: { name: "Someone new", job: "Read a message" },
  run_agent: { name: "A client", job: "Read a message" },
  carry_out: { name: "A client", job: "Sent what you approved" },
  deliver_letter: { name: "A client", job: "Sent what you approved" },
  check_mail: { name: "Gmail", job: "Looked for replies" },
};

export function jobName(kind: string | null): string {
  return JOBS[kind ?? ""]?.job ?? "The agent’s work";
}

/** A run as one line: who it was about, and what came of it. */
export function runLine(run: ActivityRow): { mark: LineMark; name: string; what: string } {
  const job = JOBS[run.job_kind ?? ""];
  const what = run.error
    ? runErrorText(run.error)
    : cleanText(run.outcome) ||
      (run.status === "running" ? "At work" : (job?.job ?? "Nothing to do"));
  return {
    mark: run.status === "failed" ? "bad" : run.status === "running" ? "agent" : "done",
    name: run.name ?? job?.name ?? "The agent",
    what,
  };
}

export function costText(usd: number): string {
  return Number(usd) > 0 ? `$${Number(usd).toFixed(4)}` : "$0";
}
