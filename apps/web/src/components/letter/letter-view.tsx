"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import type { Approval, Letter } from "@/lib/api";
import { cleanText } from "@/lib/humanize";
import { daysLate } from "@/lib/when";
import { addressee, amountText, firstName, howMany, letterKind, whenApproved } from "@/lib/words";
import type { LineMark } from "@/components/lines";
import { LiveRefresh } from "@/components/live-refresh";
import { MarkRead } from "@/components/mark-read";
import { RichText } from "@/components/rich-text";
import { flyToBand } from "@/components/shell/band";
import { useDecisions } from "@/components/shell/decisions";
import { useShell } from "@/components/shell/shell-context";
import { typing } from "@/components/shell/toasts";
import { goingBack } from "@/components/shell/way";
import { Title } from "@/components/title";
import { When } from "@/components/when";
import { useDraft } from "./draft";
import { Stage } from "./stage";

type Waiting = { id: string; name: string | null }[];

const FROM = {
  today: { href: "/today", label: "Today" },
  approvals: { href: "/approvals", label: "Approvals" },
};

const MARKS: Record<Approval["status"], LineMark> = {
  pending: "you",
  held: "held",
  approved: "held",
  executed: "done",
  rejected: "next",
  failed: "bad",
};

const HEADINGS: Record<Approval["status"], string> = {
  pending: "",
  held: ", approved",
  approved: ", on its way",
  executed: ", sent",
  rejected: ", rejected",
  failed: ", not sent",
};

export function LetterView({
  letter,
  waiting,
  from,
}: {
  letter: Letter;
  waiting: Waiting;
  from: "today" | "approvals";
}) {
  const { approval, thread, messages, deal, opportunity } = letter;
  const { id, action_type: action, delivery } = approval;
  const router = useRouter();
  const summary = useShell().summary;
  const { statusOf, approve, reject, undo } = useDecisions();
  const status = statusOf(approval);
  const back = FROM[from];

  // The list as it was when this was opened: deciding here must not renumber it.
  const [list] = useState(waiting);
  const at = list.findIndex((each) => each.id === id);
  const beside = (by: number) => `${back.href}/${list[(at + by + list.length) % list.length].id}`;
  const nextUp = waiting.find(
    (each) => each.id !== id && statusOf({ id: each.id, status: "pending" }) === "pending",
  );

  const body = typeof approval.payload.body === "string" ? approval.payload.body : "";
  const refresh = useCallback(() => router.refresh(), [router]);
  const { draft, saving, error, start, change, cancel, save } = useDraft({
    id,
    body,
    editable: status === "pending",
    onSaved: refresh,
  });
  const editing = draft !== null && status === "pending";

  const blocked = delivery?.blocked ?? null;
  const yes = useRef<HTMLButtonElement>(null);
  const sayYes = useCallback(() => {
    if (blocked) return;
    flyToBand(yes.current?.querySelector("i") ?? null, id);
    approve(approval);
  }, [approve, approval, blocked, id]);

  // a, e and r on a letter that waits; Escape leaves the edit, then the page.
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.ctrlKey || event.metaKey || event.altKey || event.repeat) return;
      if (document.querySelector("dialog[open]")) return;
      if (event.key === "Escape") {
        if (editing) cancel();
        else router.push(back.href);
        return;
      }
      if (typing(event) || editing || status !== "pending") return;
      const act = { a: sayYes, e: start, r: () => reject(approval) }[event.key];
      if (!act) return;
      event.preventDefault();
      act();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  });

  const name = thread?.contact_name ?? approval.contact_name ?? "The client";
  const to = addressee(action, name);
  const about = deal?.intent ?? opportunity?.title ?? approval.opportunity_title;
  const kind = letterKind(action, status === "executed" ? null : approval.chase_count);
  const lastIn = messages.findLast((m) => m.direction === "inbound");

  return (
    <>
      <LiveRefresh tables={["approval"]} />
      {thread && <MarkRead threadId={thread.id} messageId={lastIn?.id} />}

      <div className="back">
        <Link className="btn quiet" href={back.href}>
          {back.label}
        </Link>
        {at >= 0 && list.length > 1 && (
          <div>
            <span>
              {at + 1} of {list.length}
            </span>
            <Link className="btn" href={beside(-1)} aria-label="Previous letter" onClick={goingBack} />
            <Link className="btn" href={beside(1)} aria-label="Next letter" />
          </div>
        )}
      </div>

      <div className="who">
        <div>
          <Title>{name}</Title>
          {about && <p className="say">{about}</p>}
        </div>
        <span className="big">
          {approval.fit_score !== null ? (
            <>
              {approval.fit_score}
              <small> of 100</small>
            </>
          ) : (
            amountText(approval.amount, approval.currency)
          )}
        </span>
      </div>
      <Stage deal={deal} approval={approval} mark={MARKS[status]} />

      <div className="two">
        <div>
          <article className="letter" data-editing={editing}>
            <div className="letter-to">
              <h2>
                {kind}
                {HEADINGS[status]}
              </h2>
              <span>{delivery?.to_email ? `To ${delivery.to_email}` : `To ${name}`}</span>
            </div>
            {editing ? (
              <textarea
                className="letter-text"
                aria-label="Letter"
                autoFocus
                rows={12}
                value={draft}
                onChange={(event) => change(event.target.value)}
              />
            ) : (
              <div className="letter-text">
                <RichText text={body || "(nothing written)"} />
              </div>
            )}
            {(error ?? (status === "pending" ? (blocked ?? approval.last_error) : null)) && (
              <p className="letter-note" role="alert">
                {error ?? blocked ?? approval.last_error}
              </p>
            )}
            <div className="letter-foot">
              {editing ? (
                <>
                  <button type="button" className="btn ink" disabled={saving} onClick={save}>
                    Keep changes
                  </button>
                  <button type="button" className="btn quiet" disabled={saving} onClick={cancel}>
                    Cancel
                  </button>
                </>
              ) : (
                <Foot
                  status={status}
                  to={to}
                  approval={approval}
                  body={body}
                  yes={yes}
                  onYes={sayYes}
                  onEdit={start}
                  onNo={() => reject(approval)}
                  onUndo={() => undo(approval)}
                  next={
                    nextUp ? (
                      <Link className="btn ink end" href={`${back.href}/${nextUp.id}`}>
                        Next: {firstName(nextUp.name)}
                      </Link>
                    ) : (
                      <Link className="btn end" href={back.href}>
                        Back to {back.label}
                      </Link>
                    )
                  }
                />
              )}
            </div>
          </article>

          {messages.length > 0 && (
            <>
              <h2 className="group">Before this</h2>
              {[...messages].reverse().map((message) => {
                const theirs = message.direction === "inbound";
                return (
                  <div className="said" key={message.id}>
                    <div>
                      <h3>{theirs ? firstName(name) : "You"}</h3>
                      {summary ? <When iso={message.sent_at} now={summary.now} /> : <time>&nbsp;</time>}
                    </div>
                    {/* What a client wrote is shown exactly as they wrote it. */}
                    {theirs ? <p>{message.body}</p> : <RichText text={message.body} />}
                  </div>
                );
              })}
            </>
          )}
        </div>

        <Notes letter={letter} status={status} now={summary?.now ?? null} />
      </div>
    </>
  );
}

function Foot({
  status,
  to,
  approval,
  body,
  yes,
  onYes,
  onEdit,
  onNo,
  onUndo,
  next,
}: {
  status: Approval["status"];
  to: string;
  approval: Approval;
  body: string;
  yes: React.RefObject<HTMLButtonElement | null>;
  onYes: () => void;
  onEdit: () => void;
  onNo: () => void;
  onUndo: () => void;
  next: React.ReactNode;
}) {
  const [copied, setCopied] = useState(false);
  const byGmail = approval.delivery?.transport === "gmail";

  switch (status) {
    case "pending":
      return (
        <>
          <button
            type="button"
            className="btn yes"
            ref={yes}
            disabled={Boolean(approval.delivery?.blocked)}
            onClick={onYes}
          >
            <i />
            {byGmail ? "Approve and send" : "Approve"}
            <kbd>A</kbd>
          </button>
          <button type="button" className="btn" onClick={onEdit}>
            Edit<kbd>E</kbd>
          </button>
          <button type="button" className="btn quiet end" onClick={onNo}>
            Reject<kbd>R</kbd>
          </button>
        </>
      );
    case "held":
      return (
        <>
          <i className="mark held" />
          <span>{byGmail ? `On its way to ${to}` : "Approved"}</span>
          <button type="button" className="btn quiet" onClick={onUndo}>
            Undo<kbd>Z</kbd>
          </button>
          {next}
        </>
      );
    case "approved":
      return (
        <>
          <i className="mark held" />
          <span>On its way to {to}</span>
          {next}
        </>
      );
    case "executed": {
      if (approval.delivered_via === "gmail") {
        return (
          <>
            <i className="mark done" />
            <span>Sent to {to}</span>
            {next}
          </>
        );
      }
      return (
        <>
          <i className="mark done" />
          <span>Approved, for you to send</span>
          <button
            type="button"
            className="btn quiet"
            onClick={() =>
              navigator.clipboard.writeText(body).then(
                () => {
                  setCopied(true);
                  window.setTimeout(() => setCopied(false), 1800);
                },
                () => {},
              )
            }
          >
            {copied ? "Copied" : "Copy it"}
          </button>
          {next}
        </>
      );
    }
    case "rejected":
      return (
        <>
          <i className="mark next" />
          <span>Nothing was sent</span>
          <button type="button" className="btn end" onClick={onUndo}>
            Bring it back
          </button>
        </>
      );
    case "failed":
      return (
        <>
          <i className="mark bad" />
          <span>It didn’t reach {to}</span>
          <Link className="btn end" href="/runs">
            Try again from Activity
          </Link>
        </>
      );
  }
}

function Note({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <h3>{title}</h3>
      <p>{children}</p>
    </div>
  );
}

/** What saying yes does, how the letter travels, and why it was written. */
function Notes({
  letter,
  status,
  now,
}: {
  letter: Letter;
  status: Approval["status"];
  now: string | null;
}) {
  const { approval, opportunity, thread } = letter;
  const { delivery } = approval;
  const waiting = status === "pending";
  const late =
    now && approval.due_at && approval.invoice_status === "sent" && new Date(approval.due_at) < new Date(now)
      ? daysLate(approval.due_at, now)
      : 0;
  const why = cleanText(approval.rationale);

  return (
    <aside className="notes">
      {waiting && <Note title="When you approve">{whenApproved(approval)}</Note>}
      {waiting && delivery && !delivery.blocked && (
        <Note title="How it goes">
          {delivery.transport === "gmail"
            ? `By Gmail from ${delivery.sent_from}, as “${delivery.subject}”, with a link to opt out at the end.`
            : `${delivery.why_not ?? ""} Approving records it, and you send it yourself.`.trim()}
        </Note>
      )}
      {status === "failed" && (
        <Note title="Why it didn’t go">{approval.delivery_error ?? "Gmail didn’t accept it."}</Note>
      )}
      {approval.invoice_number && approval.action_type !== "send_invoice" && (
        <Note title={`Invoice ${approval.invoice_number}`}>
          {approval.invoice_status === "paid"
            ? "Paid in full."
            : `${amountText(approval.amount, approval.currency)}${late ? `, ${howMany(late, "day").toLowerCase()} late` : ""}. `}
          {approval.invoice_status !== "paid" && <Link href="/money">See it in Money</Link>}
        </Note>
      )}
      {why && <Note title="Why this letter">{why}</Note>}
      {opportunity?.url && (
        <Note title="The posting">
          <a href={opportunity.url} target="_blank" rel="noreferrer">
            Read it where it was found
          </a>
        </Note>
      )}
      {thread && (
        <Note title="The conversation">
          <Link href={`/threads/${thread.id}`}>Open it in Clients</Link>
        </Note>
      )}
    </aside>
  );
}
