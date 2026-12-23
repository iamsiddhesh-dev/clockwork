"use client";

import Link from "next/link";
import { useState } from "react";
import type { Approval, Letter } from "@/lib/api";
import { cleanText } from "@/lib/humanize";
import { daysLate } from "@/lib/when";
import { amountText, firstName, howMany } from "@/lib/words";
import { Back } from "@/components/back";
import { LiveRefresh } from "@/components/live-refresh";
import { MarkRead } from "@/components/mark-read";
import { useDecisions } from "@/components/shell/decisions";
import { useShell } from "@/components/shell/shell-context";
import { Title } from "@/components/title";
import { Conversation } from "./conversation";
import { LetterCard, MARKS } from "./letter-card";
import { ApprovalNotes, Note } from "./note";
import { Stage } from "./stage";

type Waiting = { id: string; name: string | null }[];

const FROM = {
  today: { href: "/today", label: "Today" },
  approvals: { href: "/approvals", label: "Approvals" },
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
  const { id } = approval;
  const summary = useShell().summary;
  const { statusOf } = useDecisions();
  const status = statusOf(approval);
  const back = FROM[from];
  const [list] = useState(() => waiting.map((each) => each.id));
  const nextUp = waiting.find(
    (each) => each.id !== id && statusOf({ id: each.id, status: "pending" }) === "pending",
  );

  const name = thread?.contact_name ?? approval.contact_name ?? "The client";
  const about = deal?.intent ?? opportunity?.title ?? approval.opportunity_title;
  const lastIn = messages.findLast((m) => m.direction === "inbound");

  return (
    <>
      <LiveRefresh tables={["approval"]} />
      {thread && <MarkRead threadId={thread.id} messageId={lastIn?.id} />}

      <Back href={back.href} label={back.label} ids={list} id={id} noun="letter" />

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
      <Stage
        deal={deal}
        action={approval.action_type}
        paid={approval.invoice_status === "paid"}
        mark={MARKS[status]}
      />

      <div className="two">
        <div>
          <LetterCard
            letter={letter}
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
          <Conversation title="Before this" messages={messages} name={name} />
        </div>

        <Notes letter={letter} status={status} now={summary?.now ?? null} />
      </div>
    </>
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
  const late =
    now && approval.due_at && approval.invoice_status === "sent" && new Date(approval.due_at) < new Date(now)
      ? daysLate(approval.due_at, now)
      : 0;
  const why = cleanText(approval.rationale);

  return (
    <aside className="notes">
      <ApprovalNotes approval={approval} status={status} />
      {approval.invoice_number && approval.action_type !== "send_invoice" && (
        <Note title={`Invoice ${approval.invoice_number}`}>
          {approval.invoice_status === "paid"
            ? "Paid in full."
            : `${amountText(approval.amount, approval.currency)}${late ? `, ${howMany(late, "day").toLowerCase()} late` : ""}. `}
          {approval.invoice_status !== "paid" && <Link href={thread ? `/money/${thread.id}` : "/money"}>See it in Money</Link>}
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
          <Link href={`/clients/${thread.id}`}>Open it in Clients</Link>
        </Note>
      )}
    </aside>
  );
}
