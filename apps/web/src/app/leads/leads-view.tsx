"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, type Opportunity, type SyncReport } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { leadName } from "@/lib/lists";
import { useWork } from "@/lib/use-work";
import { howMany, numberWord } from "@/lib/words";
import { Group, Line, Lines, type LineMark } from "@/components/lines";
import { useShell } from "@/components/shell/shell-context";
import { Title } from "@/components/title";
import { When } from "@/components/when";

/** A score at or above this is worth writing to. */
export const GOOD_FIT = 70;

const SOURCES: Record<string, string> = {
  hacker_news: "Hacker News",
  remotive: "Remotive",
  remoteok: "RemoteOK",
};

const closed = (lead: Opportunity) => lead.link_status === "closed" || lead.link_status === "gone";

export function LeadsView({
  leads,
  total,
  worth,
  looked,
  hasProfile,
}: {
  leads: Opportunity[];
  total: number;
  /** Good fits nobody has written to, on every page. */
  worth: number | null;
  /** When the boards were last read. */
  looked: string | null;
  hasProfile: boolean | undefined;
}) {
  const { summary } = useShell();
  const now = summary?.now ?? null;

  const pitched = leads.filter((l) => l.status === "pitched" || l.status === "converted");
  const rest = leads.filter((l) => !pitched.includes(l));
  const good = rest.filter((l) => (l.fit_score ?? -1) >= GOOD_FIT && !closed(l));
  const unscored = rest.filter((l) => l.fit_score === null && !closed(l));
  const poor = rest.filter((l) => !good.includes(l) && !unscored.includes(l));

  const line = (lead: Opportunity) => {
    const { name, job } = leadName(lead);
    const mark: LineMark =
      lead.status === "pitched" ? "you" : lead.status === "converted" ? "done" : "next";
    const what =
      lead.status === "pitched"
        ? "Pitch is ready"
        : lead.status === "converted"
          ? "Pitch sent"
          : closed(lead)
            ? "No longer open"
            : job;
    return (
      <Line
        key={lead.id}
        id={lead.id}
        mark={mark}
        name={name}
        what={what}
        amount={lead.fit_score === null ? "" : `${lead.fit_score} fit`}
        when={now && <When iso={lead.posted_at ?? lead.created_at} now={now} />}
        href={`/leads/${lead.id}`}
      />
    );
  };

  const title = !total
    ? "No leads yet"
    : worth
      ? `${howMany(worth, "lead")} worth a pitch`
      : "No new leads to pitch";

  return (
    <>
      <header className="head">
        <div>
          <Title>{title}</Title>
          <p className="say">
            {hasProfile === false ? (
              <>
                Nothing can be scored until there is a profile. <Link href="/settings">Fill it in</Link>.
              </>
            ) : looked && now ? (
              <>
                Scored against your work. Last looked <When iso={looked} now={now} inline />.
              </>
            ) : (
              "Scored against your work."
            )}
          </p>
        </div>
        <LookForMore score={hasProfile !== false} />
      </header>
      <Lines>
        {pitched.length > 0 && <Group title="Your pitches" />}
        {pitched.map(line)}
        {good.length > 0 && <Group title="A good fit" />}
        {good.map(line)}
        {unscored.length > 0 && <Group title="Not scored yet" />}
        {unscored.map(line)}
        {poor.length > 0 && <Group title="Probably not" />}
        {poor.map(line)}
      </Lines>
      {total === 0 && (
        <div className="empty">
          <p>Look for more, and postings from three job boards are ranked against your work here.</p>
        </div>
      )}
    </>
  );
}

/** Reads the boards, checks the postings are still open and scores the new
 *  ones, saying here what came of it. */
function LookForMore({ score }: { score: boolean }) {
  const router = useRouter();
  const { refreshSummary } = useShell();
  const [said, setSaid] = useState<string | null>(null);
  const { working, track } = useWork(setSaid);
  const busy = working.look;

  const look = () =>
    track("look", "Reading job boards", async ({ follow, say }) => {
      setSaid(null);
      const before = await api.opportunityStats(await accessToken());

      const sync = await follow<SyncReport>(
        (await api.syncOpportunities(await accessToken())).run_id,
      );
      if (sync.run.status === "failed") throw new Error("The job boards didn’t answer. Try again soon.");
      if (sync.run.status === "running") return setSaid("Still reading. New leads show up here.");
      const silent = sync.result?.sources.filter((s) => !s.ok).map((s) => SOURCES[s.kind] ?? s.kind);
      router.refresh();

      say("Checking postings");
      await follow((await api.verifyLinks(await accessToken())).run_id);
      if (score) {
        say("Scoring");
        await follow((await api.scoreOpportunities(await accessToken())).run_id, (event) => {
          // Each batch is saved as it comes back, so show it as it does.
          if (event.kind === "decision" && event.rationale?.startsWith("Scored ")) router.refresh();
        });
      }

      const after = await api.opportunityStats(await accessToken());
      const found = Math.max(0, after.total - before.total);
      const scored = Math.max(0, after.scored - before.scored);
      setSaid(
        [
          found ? `${howMany(found, "new lead")}.` : "Nothing new on the boards.",
          scored ? `Scored ${scored}.` : "",
          score && after.to_score ? `${numberWord(after.to_score)} still to score.` : "",
          silent?.length ? `${silent.join(" and ")} didn’t answer.` : "",
        ]
          .filter(Boolean)
          .join(" "),
      );
      router.refresh();
      refreshSummary();
    });

  return (
    <div className="check">
      <button type="button" className="btn" disabled={busy !== undefined} onClick={() => void look()}>
        {busy ?? "Look for more"}
      </button>
      {said && <p role="status">{said}</p>}
    </div>
  );
}
