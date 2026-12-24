"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import type { Approval, Letter } from "@/lib/api";
import { addressee, letterKind } from "@/lib/words";
import type { LineMark } from "@/components/lines";
import { RichText } from "@/components/rich-text";
import { flyToBand } from "@/components/shell/band";
import { useDecisions } from "@/components/shell/decisions";
import { typing } from "@/components/shell/toasts";
import { useDraft } from "./draft";

export const MARKS: Record<Approval["status"], LineMark> = {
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

/**
 * The letter itself, with what can be done to it: the same wherever it is
 * shown. A, E and R work while it waits, and Escape leaves an edit.
 */
export function LetterCard({
  letter,
  next,
}: {
  letter: Letter;
  /** Where to go on to, once this one is decided. */
  next: React.ReactNode;
}) {
  const { approval, thread } = letter;
  const { id, action_type: action, delivery } = approval;
  const router = useRouter();
  const { statusOf, approve, reject, undo } = useDecisions();
  const status = statusOf(approval);
  // Turned down by the client writing again, not by a person, and says so.
  const aside = status === "rejected" && approval.status === "rejected" ? approval.last_error : null;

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
  const note = error ?? (status === "pending" ? (blocked ?? approval.last_error) : aside);
  const yes = useRef<HTMLButtonElement>(null);
  const sayYes = useCallback(() => {
    if (blocked) return;
    flyToBand(yes.current?.querySelector("i") ?? null, id);
    approve(approval);
  }, [approve, approval, blocked, id]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.ctrlKey || event.metaKey || event.altKey || event.repeat) return;
      if (document.querySelector("dialog[open]")) return;
      if (event.key === "Escape") {
        if (editing) cancel();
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
  const kind = letterKind(action, status === "executed" ? null : approval.chase_count);

  return (
    <article className="letter" data-editing={editing}>
      <div className="letter-to">
        <h2>
          {kind}
          {aside ? ", put aside" : HEADINGS[status]}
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
      {note && (
        <p className="letter-note" role="alert">
          {note}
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
            next={next}
          />
        )}
      </div>
    </article>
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
          <Link className="btn end" href="/activity">
            Try again from Activity
          </Link>
        </>
      );
  }
}
