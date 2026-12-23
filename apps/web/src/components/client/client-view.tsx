"use client";

import Link from "next/link";
import type { ClientPage } from "@/lib/api";
import { cleanText } from "@/lib/humanize";
import { clientLine } from "@/lib/lists";
import { shortDay } from "@/lib/when";
import { amountText, firstName } from "@/lib/words";
import { Back } from "@/components/back";
import { Conversation } from "@/components/letter/conversation";
import { LetterCard, MARKS } from "@/components/letter/letter-card";
import { ApprovalNotes, Note } from "@/components/letter/note";
import { Stage } from "@/components/letter/stage";
import { LettersRefresh } from "@/components/live-refresh";
import { MarkRead } from "@/components/mark-read";
import { useDecisions } from "@/components/shell/decisions";
import { Title } from "@/components/title";
import { useInBrowser } from "@/components/when";
import { ContactEmail } from "./contact-email";
import { MoneyNotes } from "./money-notes";
import { ReplyBox } from "./reply-box";
import { SpamNotice } from "./spam-notice";

const FROM = {
  clients: { href: "/clients", label: "Clients" },
  money: { href: "/money", label: "Money" },
};

const CHECKS: Record<string, string> = {
  follow_up: "check in, if there is no answer",
  quote_chase: "check in about the quote",
  invoice_chase: "check whether it is paid",
};

export function ClientView({
  page,
  ids,
  from,
}: {
  page: ClientPage;
  ids: string[];
  from: "clients" | "money";
}) {
  const { thread, messages, deal, letter, money, client, check, now } = page;
  const { statusOf } = useDecisions();
  const inBrowser = useInBrowser();
  const day = (iso: string) => shortDay(new Date(iso), inBrowser ? undefined : "UTC");
  const back = FROM[from];
  const status = letter ? statusOf(letter.approval) : null;
  const name = thread.contact_name ?? "Someone new";
  const invoice = money.find((row) => row.kind === "invoice");
  const quote = money.find((row) => row.kind === "quote");
  const about = [deal?.intent, invoice?.number].filter(Boolean).join(", ");
  const lastIn = messages.findLast((m) => m.direction === "inbound");
  const why = cleanText(letter?.approval.rationale);

  return (
    <>
      <LettersRefresh />
      <MarkRead threadId={thread.id} messageId={lastIn?.id} />

      <Back href={back.href} label={back.label} ids={ids} id={thread.id} noun="client" />

      <div className="who">
        <div>
          <Title>{name}</Title>
          {about && <p className="say">{about}</p>}
        </div>
        <span className="big">{amountText(client.amount, client.currency)}</span>
      </div>
      <Stage
        deal={deal}
        action={
          letter?.approval.action_type ??
          (invoice ? "send_invoice" : quote ? "send_quote" : null)
        }
        paid={invoice?.status === "paid"}
        // Waiting on the client is a step taken, not one still ahead.
        mark={
          status
            ? MARKS[status]
            : ["quoted", "owing", "waiting"].includes(client.state)
              ? "done"
              : clientLine(client, now, day).mark
        }
      />

      <div className="two">
        <div>
          {thread.spam_reason && <SpamNotice threadId={thread.id} reason={thread.spam_reason} />}
          {letter && (
            <LetterCard
              key={letter.approval.id}
              letter={letter}
              next={
                <Link className="btn end" href={back.href}>
                  Back to {back.label}
                </Link>
              }
            />
          )}
          {!letter && client.state === "writing" && (
            <div className="panel">
              <h2>The agent is writing</h2>
              <p>You read it before it goes anywhere.</p>
            </div>
          )}
          <Conversation
            title={letter ? "Before this" : "Conversation"}
            messages={messages}
            name={name}
          />
          {!thread.spam_reason && <ReplyBox threadId={thread.id} />}
        </div>

        <aside className="notes">
          {letter && status && <ApprovalNotes approval={letter.approval} status={status} />}
          <MoneyNotes page={page} />
          {check && status !== "pending" && (
            <Note title="Next">
              On {day(check.due_at)}: {CHECKS[check.kind] ?? "check in"}.
            </Note>
          )}
          {why && <Note title="Why this letter">{why}</Note>}
          <ContactEmail threadId={thread.id} email={thread.contact_email} />
          {!letter && client.state === "new" && (
            <Note title="Nothing yet">{firstName(name)} has not said anything here.</Note>
          )}
        </aside>
      </div>
    </>
  );
}
