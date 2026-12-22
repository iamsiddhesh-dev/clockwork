"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useRef, useState } from "react";
import {
  api,
  type EvidenceItem,
  type Opportunity,
  type Source,
  type Accepted,
  type AgentEvent,
  type AgentRun,
  type LinkCheckReport,
  type ScoreReport,
  type SyncReport,
} from "@/lib/api";
import { outcomeOf, unfinished, useWork } from "@/lib/use-work";
import { formatDate } from "@/lib/format";
import { accessToken } from "@/lib/account";
import { Empty } from "@/components/ui";
import { Pager } from "@/components/pager";

const SOURCE_LABEL: Record<string, string> = {
  hacker_news: "Hacker News",
  remotive: "Remotive",
  remoteok: "RemoteOK",
};

/** Fit is a 0-100 ranking, so it gets a colour ramp rather than a badge:
 *  the point is comparing postings against each other, not bucketing. */
function fitColor(score: number | null) {
  if (score === null) return "var(--quiet)";
  if (score >= 70) return "var(--ok)";
  if (score >= 40) return "var(--warn)";
  return "var(--quiet)";
}

/** How each link state reads, and whether it blocks pitching. `gone` and
 *  `closed` are the two the agent refuses to act on. */
const LINK_STATE: Record<
  Opportunity["link_status"],
  { label: string; color: string; dead?: boolean }
> = {
  unchecked: { label: "link not checked", color: "var(--quiet)" },
  live: { label: "checked live", color: "var(--ok)" },
  closed: { label: "role closed", color: "var(--bad)", dead: true },
  gone: { label: "posting gone", color: "var(--bad)", dead: true },
  unreachable: { label: "couldn't check", color: "var(--warn)" },
};

/**
 * One reason a lead fits, with the piece of work it rests on.
 *
 * A score's evidence is checked on the server against the freelancer's
 * real repositories, portfolio projects and skills (see the agent's
 * evidence.py), and each surviving reason names its source. Showing that
 * source -- and linking to it -- is what makes the score something a
 * person can verify rather than take on trust.
 */
function EvidenceLine({ item }: { item: string | EvidenceItem }) {
  if (typeof item === "string") return <span>{item}</span>;
  const label = item.kind === "skill" ? `Skill · ${item.title}` : `${item.source} · ${item.title}`;
  return (
    <span>
      {item.text}{" "}
      {item.url ? (
        <a
          href={item.url}
          target="_blank"
          rel="noopener noreferrer"
          className="cw-mono"
          style={{ fontSize: 11, color: "var(--orange-ink)", whiteSpace: "nowrap" }}
        >
          {label} ↗
        </a>
      ) : (
        <span className="cw-mono" style={{ fontSize: 11, color: "var(--quiet)", whiteSpace: "nowrap" }}>
          {label}
        </span>
      )}
    </span>
  );
}

function checkedAgo(iso: string | null): string {
  if (!iso) return "";
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (minutes < 1) return " · just now";
  if (minutes < 60) return ` · ${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return ` · ${hours}h ago`;
  return ` · ${Math.round(hours / 24)}d ago`;
}

const STATUS_LABEL: Record<Opportunity["status"], string> = {
  new: "unscored",
  scored: "scored",
  pitched: "pitch drafted",
  dismissed: "dismissed",
  converted: "pitch sent",
};

export function OpportunityList({
  initial,
  total: initialTotal,
  pageSize,
  sources,
  hasProfile,
  toScore,
}: {
  initial: Opportunity[];
  total: number;
  pageSize: number;
  sources: Source[];
  /** `undefined` means the profile could not be read, which is not the
   *  same as there not being one -- see the page's comment. */
  hasProfile: boolean | undefined;
  /** Postings across the workspace that scoring would still take. */
  toScore: number | undefined;
}) {
  const router = useRouter();
  const [items, setItems] = useState(initial);
  const [total, setTotal] = useState(initialTotal);
  // Paged in state rather than in the URL, unlike every other list here.
  // This screen fetches, scores, checks links and dismisses rows in
  // place; navigating to change page would throw that away and re-run
  // the server render underneath it.
  const [page, setPage] = useState(1);
  /** The page on screen, for a refresh that lands after it was changed. */
  const shown = useRef(1);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  /** Fetching, scoring, checking and writing under way, each with a word on
   *  how it is going. */
  const { working, track } = useWork(setError);

  const sourceKind = useCallback(
    (id: string | null) => sources.find((s) => s.id === id)?.kind ?? "",
    [sources],
  );

  const load = useCallback(
    async (target: number) => {
      // Walks back a page at a time rather than calling itself. A
      // `useCallback` that recurses captures the identity it had when it
      // was created, so the recursive call is a stale closure the moment
      // any dependency changes -- and the lint rule that flags it is
      // right that this is a bug waiting rather than a style note. A
      // loop has no identity to go stale.
      let want = Math.max(1, target);
      for (let attempt = 0; attempt < 5; attempt += 1) {
        const result = await api.listOpportunities(await accessToken(), {
          limit: pageSize,
          offset: (want - 1) * pageSize,
        });

        // Dismissing the last row on the last page leaves that page
        // empty and unreachable-looking. Step back rather than showing a
        // blank list under a pager that says there are items.
        const lastPage = Math.max(1, Math.ceil(result.total / pageSize));
        if (result.items.length === 0 && want > 1 && result.total > 0 && want > lastPage) {
          want = Math.min(want - 1, lastPage);
          continue;
        }

        setItems(result.items);
        setTotal(result.total);
        setPage(want);
        shown.current = want;
        // The header's counts are server-rendered from the whole
        // workspace, so they go stale whenever this changes the data.
        router.refresh();
        return;
      }
    },
    [pageSize, router],
  );

  const refresh = useCallback(() => load(shown.current), [load]);

  /** Queue one piece of work, follow it, and re-read the list. `say` words a
   *  run that finished; one that failed or is still going words itself. */
  const start = useCallback(
    <T,>(
      key: string,
      line: string,
      queue: (token: string) => Promise<Accepted>,
      words: { failed: string; waiting: string },
      say: (run: AgentRun, result: T | null) => string,
      onStep?: (event: AgentEvent, say: (line: string) => void) => void,
    ) => {
      setNote(null);
      setError(null);
      return track(key, line, async (work) => {
        const { run_id } = await queue(await accessToken());
        const { run, result } = await work.follow<T>(run_id, (event) => onStep?.(event, work.say));
        const trouble = unfinished(run, words);
        if (trouble?.failed) setError(trouble.text);
        else setNote(trouble?.text ?? say(run, result));
        await refresh();
      });
    },
    [refresh, track],
  );

  const fetchLeads = () =>
    start<SyncReport>(
      "sync",
      "Fetching…",
      (token) => api.syncOpportunities(token),
      { failed: "Couldn't fetch leads.", waiting: "Still fetching. New leads will show up here." },
      (run, report) => {
        if (!report) return outcomeOf(run);
        // Report per source rather than a bare total: a feed that errored
        // otherwise looks identical to one with nothing new.
        const parts = report.sources.map((s) =>
          s.ok
            ? `${SOURCE_LABEL[s.kind] ?? s.kind} ${s.fetched}`
            : `${SOURCE_LABEL[s.kind] ?? s.kind} failed`,
        );
        return `Fetched ${report.total} — ${parts.join(" · ")}`;
      },
    );

  const scoreFit = () =>
    start<ScoreReport>(
      "score",
      "Scoring…",
      (token) => api.scoreOpportunities(token, 10),
      { failed: "Couldn't score them.", waiting: "Still scoring. Scores will show up here." },
      (run, report) => {
        if (!report) return outcomeOf(run);
        const skipped = Object.values(report.skipped).reduce((a, b) => a + b, 0);
        const aside = skipped > 0 ? ` ${skipped} set aside: no skill match, budget or dead link.` : "";
        return (
          (report.failed > 0
            ? `Scored ${report.scored}, ${report.failed} failed (usually a rate limit — try again).`
            : `Scored ${report.scored}.`) + aside
        );
      },
      (event, say) => {
        // Each batch is saved as it comes back, so show it as it does.
        if (event.kind === "decision" && event.rationale?.startsWith("Scored ")) {
          say(`${event.rationale}…`);
          void refresh();
        }
      },
    );

  const checkLinks = () =>
    start<LinkCheckReport>(
      "verify",
      "Checking…",
      (token) => api.verifyLinks(token, 40, true),
      { failed: "Couldn't check the links.", waiting: "Still checking links." },
      (run, report) => {
        if (!report) return outcomeOf(run);
        if (report.checked === 0) return "Every link was checked recently.";
        const dead = report.gone + report.closed;
        return dead > 0
          ? `Checked ${report.checked} — ${report.live} live, ${dead} no longer open.`
          : `Checked ${report.checked} — all still live.`;
      },
    );

  const pitch = (id: string) =>
    start(
      `pitch-${id}`,
      "Writing…",
      (token) => api.pitchOpportunity(token, id),
      {
        failed: "Couldn't draft the pitch.",
        waiting: "Still writing. The pitch will appear in the Approval Inbox.",
      },
      (run) => outcomeOf(run),
    );

  async function handleDismiss(id: string) {
    // Optimistic: the card goes immediately, then the page is re-read so
    // the row that moved up from the next page takes its place rather
    // than leaving a gap until something else triggers a fetch.
    setItems((prev) => prev.filter((o) => o.id !== id));
    setTotal((n) => Math.max(0, n - 1));
    try {
      await api.dismissOpportunity(await accessToken(), id);
      await refresh();
    } catch (err) {
      setError((err as Error).message);
      await refresh();
    }
  }

  // Dismissed rows are excluded by the API now, not here: filtering
  // after paging is how a page of ten arrives holding seven. Ordering is
  // the query's too, so page two continues page one instead of being
  // re-sorted against a different set.
  const visible = items;

  return (
    <>
      <div className="cw-row">
        <button
          className="cw-btn cw-btn-primary"
          disabled={working.sync !== undefined}
          onClick={() => void fetchLeads()}
        >
          {working.sync ?? "Fetch leads"}
        </button>

        <button
          className="cw-btn"
          disabled={working.score !== undefined || hasProfile === false || toScore === 0}
          title={
            hasProfile === false
              ? "Fill in your profile first — scoring compares postings against it"
              : toScore === 0
                ? "Nothing left to score"
                : undefined
          }
          onClick={() => void scoreFit()}
        >
          {working.score ?? `Score fit${toScore ? ` (${toScore} left)` : ""}`}
        </button>

        <button
          className="cw-btn"
          disabled={working.verify !== undefined || total === 0}
          title="Check every posting still resolves and is still open"
          onClick={() => void checkLinks()}
        >
          {working.verify ?? "Check links"}
        </button>

        {note && <span style={{ fontSize: 12.5, color: "var(--dim)" }}>{note}</span>}
        {error && <span style={{ fontSize: 12.5, color: "var(--bad)" }}>{error}</span>}
      </div>

      {hasProfile === false && (
        <div
          className="cw-card"
          style={{ padding: 18, borderColor: "var(--orange-bd)", background: "var(--orange-bg)" }}
        >
          <p style={{ margin: 0, fontSize: 13.5, lineHeight: 1.6, color: "var(--sub)" }}>
            No profile yet, so nothing can be scored.{" "}
            <Link href="/settings" style={{ color: "var(--orange-ink)", fontWeight: 600 }}>
              Fill it in
            </Link>
            .
          </p>
        </div>
      )}

      {visible.length === 0 ? (
        <Empty title="Nothing sourced yet">
          Hit <strong>Fetch leads</strong> to pull from three job boards.
        </Empty>
      ) : (
        <div className="cw-stack">
          {visible.map((opportunity) => {
            const evidence = opportunity.fit_evidence?.evidence ?? [];
            const concerns = opportunity.fit_evidence?.concerns ?? [];
            const link = LINK_STATE[opportunity.link_status] ?? LINK_STATE.unchecked;
            const canPitch =
              hasProfile !== false &&
              opportunity.fit_score !== null &&
              opportunity.status === "scored" &&
              !link.dead;

            return (
              <article
                key={opportunity.id}
                className="cw-card"
                style={{
                  padding: 24,
                  // A dead posting stays visible -- it is evidence the
                  // checking happened -- but stops competing for
                  // attention with the ones worth reading.
                  opacity: link.dead ? 0.55 : 1,
                  borderColor: link.dead ? "var(--rim)" : undefined,
                }}
              >
                <div style={{ display: "flex", flexWrap: "wrap", gap: 24 }}>
                  <div style={{ flex: "1 1 340px", minWidth: 0 }}>
                    <div className="cw-row" style={{ gap: 10 }}>
                      <span className="cw-label">
                        {SOURCE_LABEL[sourceKind(opportunity.source_id)] ?? ""}
                        {opportunity.author ? `${sourceKind(opportunity.source_id) ? " · " : ""}${opportunity.author}` : ""}
                        {opportunity.posted_at ? ` · ${formatDate(opportunity.posted_at)}` : ""}
                      </span>
                      <span
                        className="cw-mono"
                        style={{ fontSize: 10.5, color: link.color }}
                        title={opportunity.link_note ?? undefined}
                      >
                        {link.label}
                        {opportunity.link_status !== "unchecked"
                          ? checkedAgo(opportunity.link_checked_at)
                          : ""}
                      </span>
                    </div>

                    <h2
                      style={{
                        margin: "14px 0 0",
                        fontSize: 19,
                        fontWeight: 600,
                        letterSpacing: "-0.03em",
                        lineHeight: 1.25,
                        maxWidth: "34ch",
                        textWrap: "balance",
                      }}
                    >
                      {opportunity.title ?? "Untitled posting"}
                    </h2>

                    {opportunity.fit_rationale && (
                      <p
                        style={{
                          margin: "14px 0 0",
                          fontSize: 13.5,
                          lineHeight: 1.6,
                          color: "var(--dim)",
                          maxWidth: "58ch",
                        }}
                      >
                        {opportunity.fit_rationale}
                      </p>
                    )}

                    {(evidence.length > 0 || concerns.length > 0) && (
                      <ul
                        style={{
                          listStyle: "none",
                          margin: "18px 0 0",
                          padding: 0,
                          display: "flex",
                          flexDirection: "column",
                          gap: 8,
                        }}
                      >
                        {evidence.map((line, i) => (
                          <li
                            key={`e${i}`}
                            style={{ display: "flex", gap: 10, fontSize: 13, lineHeight: 1.5, color: "var(--sub)" }}
                          >
                            <span className="cw-mono" style={{ color: "var(--ok)", flex: "none" }}>
                              +
                            </span>
                            <EvidenceLine item={line} />
                          </li>
                        ))}
                        {concerns.map((line, i) => (
                          <li
                            key={`c${i}`}
                            style={{ display: "flex", gap: 10, fontSize: 13, lineHeight: 1.5, color: "var(--quiet)" }}
                          >
                            <span className="cw-mono" style={{ flex: "none" }}>
                              −
                            </span>
                            {line}
                          </li>
                        ))}
                      </ul>
                    )}

                    <details style={{ marginTop: 16 }}>
                      <summary
                        style={{ cursor: "pointer", fontSize: 12.5, color: "var(--quiet)" }}
                      >
                        Show the posting
                      </summary>
                      <pre
                        className="cw-scroll-x"
                        style={{
                          margin: "10px 0 0",
                          maxHeight: 260,
                          overflowY: "auto",
                          whiteSpace: "pre-wrap",
                          border: "1px solid var(--rim)",
                          background: "var(--sheet)",
                          borderRadius: 12,
                          padding: 14,
                          fontFamily: "inherit",
                          fontSize: 12.5,
                          lineHeight: 1.6,
                          color: "var(--dim)",
                        }}
                      >
                        {opportunity.body}
                      </pre>
                    </details>

                    <div className="cw-row" style={{ gap: 9, marginTop: 20 }}>
                      {opportunity.status === "converted" ? (
                        // Approved and sent. Offering "Draft a pitch" here,
                        // even disabled, read as though the approval had
                        // been lost.
                        <>
                          <span className="cw-status" style={{ color: "var(--ok)", alignSelf: "center" }}>
                            Pitch sent
                          </span>
                          {opportunity.deal?.thread_id && (
                            <Link
                              href={`/threads/${opportunity.deal.thread_id}`}
                              className="cw-btn cw-btn-sm cw-btn-primary"
                            >
                              Open conversation
                            </Link>
                          )}
                        </>
                      ) : opportunity.status === "pitched" ? (
                        <Link href="/approvals" className="cw-btn cw-btn-sm cw-btn-primary">
                          Pitch waiting for you
                        </Link>
                      ) : (
                        <button
                          className="cw-btn cw-btn-sm cw-btn-primary"
                          disabled={!canPitch || working[`pitch-${opportunity.id}`] !== undefined}
                          title={
                            link.dead
                              ? opportunity.link_note ??
                                "This posting is no longer open — pitching it would waste your time"
                              : hasProfile === false
                                ? "A pitch has to cite your portfolio — fill in your profile first"
                                : opportunity.fit_score === null
                                  ? "Score it first, so the pitch has evidence to cite"
                                  : undefined
                          }
                          onClick={() => void pitch(opportunity.id)}
                        >
                          {working[`pitch-${opportunity.id}`] ?? "Draft a pitch"}
                        </button>
                      )}

                      {opportunity.url && (
                        // RemoteOK's licence requires attribution wherever
                        // its results are shown -- this link is that, not
                        // decoration.
                        <a
                          href={opportunity.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="cw-btn cw-btn-sm cw-btn-quiet"
                        >
                          View original
                        </a>
                      )}
                      <button
                        className="cw-btn cw-btn-sm cw-btn-quiet"
                        onClick={() => handleDismiss(opportunity.id)}
                      >
                        Dismiss
                      </button>

                      {link.dead && (
                        <span style={{ flex: "1 1 100%", fontSize: 12.5, color: "var(--bad)" }}>
                          Not pitchable: {opportunity.link_note ?? "the posting is no longer open"}.
                        </span>
                      )}
                    </div>
                  </div>

                  <div style={{ flex: "0 0 auto", display: "flex", gap: 26, alignItems: "flex-start" }}>
                    <div>
                      <div className="cw-label">Fit</div>
                      <div
                        className="cw-num"
                        style={{
                          marginTop: 10,
                          fontSize: 34,
                          letterSpacing: "-0.045em",
                          color: fitColor(opportunity.fit_score),
                        }}
                      >
                        {opportunity.fit_score ?? "—"}
                      </div>
                      <div className="cw-mono" style={{ marginTop: 8, fontSize: 11, color: "var(--quiet)" }}>
                        {STATUS_LABEL[opportunity.status]}
                      </div>
                      {opportunity.fit_evidence?.method === "keywords" && (
                        <div
                          className="cw-mono"
                          style={{ marginTop: 6, fontSize: 11, color: "var(--warn)" }}
                          title="No model had room to read this one. The score counts the skills it names."
                        >
                          not AI-scored
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}

      <Pager
        page={page}
        pageSize={pageSize}
        total={total}
        noun="posting"
        onPage={(n) => {
          void load(n);
          // A tall card list leaves you halfway down the previous page
          // otherwise, looking at row six of the new one. The main column
          // is the scroll container on desktop, not the window -- falling
          // back to the window covers the narrow layout, where the shell
          // is not height-constrained and the document scrolls as usual.
          const main = document.querySelector(".cw-main");
          if (main && main.scrollHeight > main.clientHeight) {
            main.scrollTo({ top: 0, behavior: "smooth" });
          } else {
            window.scrollTo({ top: 0, behavior: "smooth" });
          }
        }}
      />
    </>
  );
}
