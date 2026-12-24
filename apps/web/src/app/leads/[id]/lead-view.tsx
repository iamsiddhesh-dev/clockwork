"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, type EvidenceItem, type Letter, type Opportunity } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { cleanText, stepLabel } from "@/lib/humanize";
import { leadName } from "@/lib/lists";
import { outcomeOf, unfinished, useWork } from "@/lib/use-work";
import { Back } from "@/components/back";
import { LetterCard } from "@/components/letter/letter-card";
import { ApprovalNotes, Note } from "@/components/letter/note";
import { LiveRefresh } from "@/components/live-refresh";
import { useDecisions } from "@/components/shell/decisions";
import { useShell } from "@/components/shell/shell-context";
import { useToasts } from "@/components/shell/toasts";
import { Title } from "@/components/title";
import { When } from "@/components/when";

const SOURCES: Record<string, string> = {
  hacker_news: "Hacker News",
  remotive: "Remotive",
  remoteok: "RemoteOK",
};

const LINK: Record<Opportunity["link_status"], string> = {
  unchecked: "",
  live: "still open when last checked",
  closed: "the role is closed",
  gone: "the posting is gone",
  unreachable: "it couldn’t be checked",
};

/** One reason it fits, with the piece of work it rests on. */
function Reason({ item }: { item: string | EvidenceItem }) {
  if (typeof item === "string") return <p>{item}</p>;
  const label = item.kind === "skill" ? `Your skill: ${item.title}` : `${item.source}: ${item.title}`;
  return (
    <p>
      {item.text}{" "}
      {item.url ? (
        <a href={item.url} target="_blank" rel="noopener noreferrer">
          {label}
        </a>
      ) : (
        <span className="from">{label}</span>
      )}
    </p>
  );
}

export function LeadView({
  opportunity: lead,
  letter,
  ids,
  source,
}: {
  opportunity: Opportunity;
  letter: Letter | null;
  ids: string[];
  source: string | null;
}) {
  const router = useRouter();
  const { summary, refreshSummary } = useShell();
  const { statusOf } = useDecisions();
  const { show, hide } = useToasts();
  const [aside, setAside] = useState(lead.status === "dismissed");
  const [error, setError] = useState<string | null>(null);
  const { working, track } = useWork(setError);
  const writing = working.pitch;

  const { name, job } = leadName(lead);
  const evidence = lead.fit_evidence?.evidence ?? [];
  const concerns = lead.fit_evidence?.concerns ?? [];
  const dead = lead.link_status === "closed" || lead.link_status === "gone";
  const status = letter ? statusOf(letter.approval) : null;
  const cannot = dead
    ? "This posting is no longer open."
    : lead.fit_score === null
      ? "It has to be scored first, so the pitch has something to cite."
      : null;

  async function setDismissed(dismissed: boolean) {
    setAside(dismissed);
    hide(lead.id);
    try {
      const token = await accessToken();
      await (dismissed ? api.dismissOpportunity : api.restoreOpportunity)(token, lead.id);
      if (dismissed) {
        show({
          id: lead.id,
          mark: "next",
          text: "Set aside",
          ms: 7000,
          undo: () => void setDismissed(false),
        });
      }
    } catch (err) {
      setAside(!dismissed);
      show({ id: lead.id, mark: "bad", text: (err as Error).message, ms: 9000 });
    }
    router.refresh();
    refreshSummary();
  }

  const write = () =>
    track("pitch", "Writing the pitch", async ({ follow, say }) => {
      setError(null);
      const { run_id } = await api.pitchOpportunity(await accessToken(), lead.id);
      const { run } = await follow(run_id, (event) => {
        if (event.kind === "tool_result") say(stepLabel(event.tool_name));
      });
      const trouble = unfinished(run, {
        failed: "Couldn’t write the pitch.",
        waiting: "Still writing. It will wait for you here.",
      });
      if (trouble) setError(trouble.text);
      else show({ id: "pitch", mark: "done", text: outcomeOf(run), ms: 7000 });
      router.refresh();
      refreshSummary();
    });

  return (
    <>
      <LiveRefresh tables={["approval"]} />
      <Back href="/leads" label="Leads" ids={ids} id={lead.id} noun="lead" />

      <div className="who">
        <div>
          <Title>{name}</Title>
          {job && <p className="say">{job}</p>}
        </div>
        {lead.fit_score !== null && (
          <span className="big">
            {lead.fit_score}
            <small> of 100</small>
          </span>
        )}
      </div>

      <div className="two">
        <div>
          {letter && (
            <LetterCard
              letter={letter}
              next={
                <Link className="btn end" href="/leads">
                  Back to Leads
                </Link>
              }
            />
          )}
          <h2 className="group">The posting</h2>
          {(lead.fit_rationale || evidence.length > 0) && (
            <div className="said">
              <h3>Why it fits</h3>
              <div className="reasons">
                {lead.fit_rationale && <p>{lead.fit_rationale}</p>}
                {evidence.map((item, i) => (
                  <Reason key={i} item={item} />
                ))}
              </div>
            </div>
          )}
          {concerns.length > 0 && (
            <div className="said">
              <h3>Watch for</h3>
              <div className="reasons">
                {concerns.map((concern, i) => (
                  <p key={i}>{concern}</p>
                ))}
              </div>
            </div>
          )}
          <div className="said">
            <h3>Found on</h3>
            <p>
              {SOURCES[source ?? ""] ?? "A job board"}
              {lead.posted_at && summary && (
                <>
                  , <When iso={lead.posted_at} now={summary.now} inline />
                </>
              )}
              {LINK[lead.link_status] && `. ${lead.link_status === "live" ? "It was " : ""}${LINK[lead.link_status]}`}
              .
            </p>
          </div>
          {lead.body && (
            <details className="posting">
              <summary>Read the posting</summary>
              <p>{cleanText(lead.body)}</p>
            </details>
          )}

          {!letter && (
            <div className="offer">
              {lead.status === "converted" ? (
                lead.deal && (
                  <Link className="btn ink" href={`/clients/${lead.deal.thread_id}`}>
                    Open the conversation
                  </Link>
                )
              ) : aside ? (
                <>
                  <button type="button" className="btn" onClick={() => void setDismissed(false)}>
                    Bring it back
                  </button>
                  <span>Set aside.</span>
                </>
              ) : (
                <>
                  <button
                    type="button"
                    className="btn ink"
                    disabled={writing !== undefined || cannot !== null}
                    onClick={() => void write()}
                  >
                    {writing ?? "Write a pitch"}
                  </button>
                  <span>{cannot ?? "You read it before it goes anywhere."}</span>
                  <button type="button" className="btn quiet end" onClick={() => void setDismissed(true)}>
                    Not for me
                  </button>
                </>
              )}
            </div>
          )}
          {error && (
            <p className="problem" role="alert">
              {error}
            </p>
          )}
        </div>

        <aside className="notes">
          {letter && status && <ApprovalNotes approval={letter.approval} status={status} />}
          {lead.url && (
            // RemoteOK's licence asks for this link wherever its results show.
            <Note title="The original">
              <a href={lead.url} target="_blank" rel="noopener noreferrer">
                Open it on {SOURCES[source ?? ""] ?? "the job board"}
              </a>
            </Note>
          )}
          {lead.fit_evidence?.method === "keywords" && (
            <Note title="Scored without a model">
              None had room, so the score counts the skills the posting names.
            </Note>
          )}
        </aside>
      </div>
    </>
  );
}
