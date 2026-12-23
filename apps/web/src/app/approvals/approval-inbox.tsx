"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { api, type Approval, type Delivery } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { followRun } from "@/lib/follow-run";
import { useLive } from "@/lib/live";
import { Empty } from "@/components/ui";
import { RichText } from "@/components/rich-text";
import { approvalEffects, cleanText, runErrorText } from "@/lib/humanize";
import { actionVerb, subjectOf, workflowOf } from "./labels";

/** Without the live connection, and with it. */
const POLL_MS = 5000;
const LIVE_POLL_MS = 60_000;

function timeOf(iso: string) {
  return new Date(iso).toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit" });
}

/** Where this message goes if approved, or that it goes nowhere by itself. */
function HowItGoes({ delivery }: { delivery?: Delivery }) {
  if (delivery?.blocked) return <span style={{ color: "var(--bad)" }}>{delivery.blocked}</span>;
  if (delivery?.transport !== "gmail") {
    return (
      <>
        {delivery?.why_not} Approving records it, and you send it yourself.
      </>
    );
  }
  return (
    <>
      By Gmail, as soon as you approve.
      <dl style={{ margin: "8px 0 0", overflowWrap: "anywhere" }}>
        {[
          ["From", delivery.sent_from],
          ["To", delivery.to_email],
          ["Subject", delivery.subject],
        ].map(([name, value]) => (
          <div key={name}>
            <dt style={{ display: "inline", color: "var(--quiet)" }}>{name}: </dt>
            <dd style={{ display: "inline", margin: 0 }}>{value}</dd>
          </div>
        ))}
      </dl>
      <span style={{ color: "var(--quiet)" }}>An opt-out link is added at the end.</span>
    </>
  );
}

export function ApprovalInbox({ initialApprovals }: { initialApprovals: Approval[] }) {
  const router = useRouter();
  const [approvals, setApprovals] = useState<Approval[]>(initialApprovals);
  const [selected, setSelected] = useState(0);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  /** An approved message that could not be sent, and the run that says why. */
  const [unsent, setUnsent] = useState<{ runId: string; why: string } | null>(null);

  // Stops following sends when the screen is left. They go on without it.
  const leaving = useRef<AbortController | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    leaving.current = controller;
    return () => controller.abort();
  }, []);

  // Cards decided here. A list asked for before the decision was saved
  // still holds them, and would put them back.
  const decidedHere = useRef(new Set<string>());

  // Don't clobber a card mid-edit out from under the user.
  const refresh = useCallback(() => {
    if (editingId !== null) return;
    accessToken()
      .then((token) => api.listApprovals(token, "pending"))
      .then((list) => {
        const next = list.filter((a) => !decidedHere.current.has(a.id));
        setApprovals(next);
        // The page's heading and the decided list are the server's: draw them
        // again when the inbox stops matching what they were drawn with.
        if (next.length !== initialApprovals.length) router.refresh();
      })
      .catch(() => {
        /* transient poll failure -- keep stale data rather than blanking */
      });
  }, [editingId, initialApprovals.length, router]);

  useLive(refresh, {
    tables: ["approval"],
    connects: true,
    everyMs: POLL_MS,
    liveEveryMs: LIVE_POLL_MS,
  });

  // Derived, not synced via effect: clamp instead of storing an
  // out-of-range index when the list shrinks after approve/reject.
  const safeSelected = Math.min(selected, Math.max(approvals.length - 1, 0));

  // Approving answers once everything is recorded and the message is queued.
  // The decided list says "Sending" until its run ends, then "Sent".
  const followSend = useCallback(
    async (runId: string) => {
      try {
        const run = await followRun(runId, { signal: leaving.current?.signal });
        if (run.status === "failed") setUnsent({ runId, why: runErrorText(run.error) });
        router.refresh();
      } catch {
        /* left the screen, or lost the stream: the list below still knows */
      }
    },
    [router],
  );

  const decide = useCallback(
    async (approval: Approval, verb: "approve" | "reject") => {
      setBusyId(approval.id);
      setError(null);
      // Optimistic: the card goes immediately, and is put back if the
      // call fails. Waiting on a round trip for every keypress makes the
      // keyboard flow feel broken.
      decidedHere.current.add(approval.id);
      setApprovals((prev) => prev.filter((a) => a.id !== approval.id));
      try {
        const account = await accessToken();
        if (verb === "approve") {
          const { run_id } = await api.approve(account, approval.id);
          void followSend(run_id);
        } else {
          await api.reject(account, approval.id);
        }
        // The decided list below is server-rendered, so it only learns
        // about this decision on a refresh. Without one, approving made
        // the card vanish with nowhere on screen saying what became of it.
        router.refresh();
      } catch (err) {
        decidedHere.current.delete(approval.id);
        setApprovals((prev) => [approval, ...prev.filter((a) => a.id !== approval.id)]);
        setError(`Couldn't ${verb}: ${(err as Error).message}`);
      } finally {
        setBusyId(null);
      }
    },
    [router, followSend],
  );

  const startEdit = (approval: Approval) => {
    setEditingId(approval.id);
    setDraft(typeof approval.payload.body === "string" ? approval.payload.body : "");
  };

  const saveEdit = async (approval: Approval) => {
    setError(null);
    try {
      const account = await accessToken();
      const updated = await api.editApproval(account, approval.id, { body: draft });
      setApprovals((prev) => prev.map((a) => (a.id === approval.id ? updated : a)));
    } catch (err) {
      setError(`Couldn't save edit: ${(err as Error).message}`);
    } finally {
      setEditingId(null);
    }
  };

  // a / r / e on the selected card, j/k or arrows to move selection.
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (editingId !== null) {
        if (e.key === "Escape") setEditingId(null);
        return;
      }
      const active = document.activeElement;
      if (active && (active.tagName === "INPUT" || active.tagName === "TEXTAREA")) return;

      const current = approvals[safeSelected];
      if (!current) return;

      if (e.key === "a") {
        e.preventDefault();
        decide(current, "approve");
      } else if (e.key === "r") {
        e.preventDefault();
        decide(current, "reject");
      } else if (e.key === "e") {
        e.preventDefault();
        startEdit(current);
      } else if (e.key === "j" || e.key === "ArrowDown") {
        e.preventDefault();
        setSelected((s) => Math.min(s + 1, approvals.length - 1));
      } else if (e.key === "k" || e.key === "ArrowUp") {
        e.preventDefault();
        setSelected((s) => Math.max(s - 1, 0));
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [approvals, safeSelected, editingId, decide]);

  const problem = {
    margin: 0,
    fontSize: 13,
    color: "var(--bad)",
    border: "1px solid var(--rim)",
    borderRadius: 12,
    padding: "10px 14px",
  };
  const notices = (
    <>
      {error && (
        <p role="alert" style={problem}>
          {error}
        </p>
      )}
      {unsent && (
        <p role="alert" style={problem}>
          Approved, but it couldn&apos;t be sent. {unsent.why}{" "}
          <Link href={`/runs/${unsent.runId}`} style={{ textDecoration: "underline" }}>
            See what happened
          </Link>
          , or retry it from{" "}
          <Link href="/runs" style={{ textDecoration: "underline" }}>
            Runs
          </Link>
          .
        </p>
      )}
    </>
  );

  // The last card gone must not take the news about it along.
  if (approvals.length === 0) {
    return (
      <>
        {notices}
        <Empty title="Nothing waiting on you">
          Anything the agent wants to send a client appears here first.
        </Empty>
      </>
    );
  }

  return (
    <>
      {notices}

      <div className="cw-stack">
        {approvals.map((approval, index) => {
          const isSelected = index === safeSelected;
          const isEditing = editingId === approval.id;
          const isBusy = busyId === approval.id;
          const subject = subjectOf(approval);
          const effects = approvalEffects(
            approval.action_type,
            approval.state_diff as Record<string, unknown> | null,
          );
          const sources = approval.citations?.length ?? 0;

          return (
            <article
              key={approval.id}
              onClick={() => setSelected(index)}
              style={{
                cursor: "pointer",
                border: `1px solid ${isSelected ? "var(--rim2)" : "var(--rim)"}`,
                borderRadius: "var(--r-card)",
                background: "var(--glass)",
                backdropFilter: "blur(16px)",
                boxShadow: isSelected
                  ? "var(--hi), 0 18px 50px -28px rgba(0,0,0,.9)"
                  : "var(--hi)",
                opacity: isBusy ? 0.5 : 1,
                transition: "border-color var(--t), box-shadow var(--t), opacity var(--t)",
              }}
            >
              <div className="cw-approval-grid">
                <div style={{ minWidth: 0, padding: 24 }}>
                  <div className="cw-row" style={{ gap: 10 }}>
                    <span
                      className="cw-status"
                      style={{
                        color: approval.risk === "high" ? "var(--bad)" : "var(--warn)",
                      }}
                    >
                      {approval.risk} risk
                    </span>
                    <span style={{ width: 1, height: 11, background: "var(--rim2)" }} />
                    <span className="cw-mono" style={{ fontSize: 11, color: "var(--quiet)" }}>
                      {workflowOf(approval.action_type)}
                    </span>
                    <time
                      className="cw-mono"
                      style={{ marginLeft: "auto", fontSize: 11, color: "var(--quiet)" }}
                      dateTime={approval.created_at}
                    >
                      {timeOf(approval.created_at)}
                    </time>
                  </div>

                  <h2
                    style={{
                      margin: "16px 0 0",
                      fontSize: 20,
                      fontWeight: 600,
                      letterSpacing: "-0.028em",
                      lineHeight: 1.3,
                    }}
                  >
                    {actionVerb(approval.action_type)}
                  </h2>
                  {subject && (
                    <p style={{ margin: "6px 0 0", fontSize: 13.5, color: "var(--dim)" }}>
                      {subject}
                    </p>
                  )}
                  {approval.rationale && (
                    <p
                      style={{
                        margin: "14px 0 0",
                        fontSize: 13.5,
                        lineHeight: 1.6,
                        color: "var(--sub)",
                        maxWidth: "62ch",
                      }}
                    >
                      {cleanText(approval.rationale)}
                    </p>
                  )}

                  {isEditing ? (
                    <textarea
                      className="cw-input"
                      autoFocus
                      value={draft}
                      onChange={(e) => setDraft(e.target.value)}
                      style={{
                        marginTop: 18,
                        minHeight: 220,
                        fontSize: 13,
                        lineHeight: 1.7,
                        resize: "vertical",
                      }}
                    />
                  ) : (
                    <div
                      style={{
                        margin: "18px 0 0",
                        whiteSpace: "pre-wrap",
                        border: "1px solid var(--rim)",
                        background: "var(--sheet)",
                        borderRadius: 14,
                        padding: 18,
                        fontFamily: "inherit",
                        fontSize: 13,
                        lineHeight: 1.7,
                        color: "var(--sub)",
                        boxShadow: "var(--hi)",
                      }}
                    >
                      <RichText text={String(approval.payload.body ?? "(no body)")} />
                    </div>
                  )}

                  <div className="cw-row" style={{ gap: 9, marginTop: 18 }}>
                    {isEditing ? (
                      <>
                        <button
                          className="cw-btn cw-btn-primary"
                          onClick={() => saveEdit(approval)}
                        >
                          Save edit
                        </button>
                        <button className="cw-btn" onClick={() => setEditingId(null)}>
                          Cancel
                        </button>
                      </>
                    ) : (
                      <>
                        <button
                          className="cw-btn cw-btn-primary"
                          disabled={isBusy || Boolean(approval.delivery?.blocked)}
                          onClick={() => decide(approval, "approve")}
                        >
                          Approve
                        </button>
                        <button
                          className="cw-btn"
                          disabled={isBusy}
                          onClick={() => decide(approval, "reject")}
                        >
                          Reject
                        </button>
                        <button className="cw-btn cw-btn-quiet" onClick={() => startEdit(approval)}>
                          Edit
                        </button>
                      </>
                    )}
                  </div>
                </div>

                {/* The rail: what it read, and what changes if you say yes.
                    Every figure here is a stored value -- there is no
                    invented confidence score. */}
                <div className="cw-approval-rail">
                  <div>
                    <div className="cw-label">Evidence</div>
                    <div className="cw-num" style={{ marginTop: 10, fontSize: 23 }}>
                      {sources}
                    </div>
                    <div style={{ marginTop: 6, fontSize: 12.5, color: "var(--quiet)" }}>
                      {sources === 1 ? "source read" : "sources read"}
                    </div>
                  </div>

                  <div>
                    <div className="cw-label">If you approve</div>
                    <ul style={{ listStyle: "none", margin: "10px 0 0", padding: 0 }}>
                      {effects.map((line) => (
                        <li
                          key={line}
                          style={{ fontSize: 13, lineHeight: 1.55, color: "var(--dim)", marginTop: 4 }}
                        >
                          {line}
                        </li>
                      ))}
                    </ul>
                  </div>

                  <div>
                    <div className="cw-label">How it goes</div>
                    <div style={{ marginTop: 10, fontSize: 13, lineHeight: 1.55, color: "var(--dim)" }}>
                      <HowItGoes delivery={approval.delivery} />
                    </div>
                  </div>
                </div>
              </div>
            </article>
          );
        })}
      </div>
    </>
  );
}
