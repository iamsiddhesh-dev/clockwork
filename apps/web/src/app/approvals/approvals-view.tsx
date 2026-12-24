"use client";

import Link from "next/link";
import type { Approval } from "@/lib/api";
import { amountText, howMany, letterAbout, letterKind } from "@/lib/words";
import { LettersRefresh } from "@/components/live-refresh";
import { Group, Line, Lines, type LineMark } from "@/components/lines";
import { useDecisions } from "@/components/shell/decisions";
import { Title } from "@/components/title";
import { When } from "@/components/when";

/** How often to ask whether anything changed, without the live connection. */
const POLL_MS = 5000;

type Place = "waiting" | "sending" | "decided";

const PLACES: Record<Approval["status"], Place> = {
  pending: "waiting",
  held: "sending",
  approved: "sending",
  executed: "decided",
  rejected: "decided",
  failed: "decided",
};

const OUTCOMES: Partial<Record<Approval["status"], { mark: LineMark; text: string }>> = {
  executed: { mark: "done", text: "sent" },
  rejected: { mark: "next", text: "rejected" },
  failed: { mark: "bad", text: "couldn’t be sent" },
};

export function ApprovalsView({
  waiting,
  sending,
  decided,
  now,
}: {
  waiting: Approval[];
  sending: Approval[];
  decided: Approval[];
  now: string;
}) {
  const { statusOf } = useDecisions();

  // As the server has them: only a card the client overtook is turned down with a reason.
  const aside = new Set(
    decided.filter((card) => card.status === "rejected" && card.last_error).map((card) => card.id),
  );

  // By what each is now, counting what was pressed a moment ago. The lists are
  // read one after the other, so a letter can be in two of them.
  const all = new Map<string, Approval>();
  for (const card of [...waiting, ...sending, ...decided]) {
    all.set(card.id, { ...card, status: statusOf(card) });
  }
  const at = (place: Place) => [...all.values()].filter((card) => PLACES[card.status] === place);
  const mine = at("waiting");
  const going = at("sending");
  const done = at("decided");

  const line = (card: Approval, mark: LineMark, what: string, when: React.ReactNode) => (
    <Line
      key={card.id}
      id={card.id}
      mark={mark}
      name={card.contact_name ?? "The client"}
      what={what}
      amount={card.fit_score !== null ? `${card.fit_score} fit` : amountText(card.amount, card.currency)}
      when={when}
      href={`/approvals/${card.id}`}
      about={card.id}
    />
  );
  const named = (card: Approval, chased = card.chase_count) => {
    const about = letterAbout(card);
    return `${letterKind(card.action_type, chased)}${about ? `, ${about}` : ""}`;
  };

  return (
    <>
      <LettersRefresh everyMs={POLL_MS} />
      <header className="head">
        <div>
          <Title>
            {mine.length ? `${howMany(mine.length, "letter")} to approve` : "No letters to approve"}
          </Title>
          <p className="say">Nothing reaches a client until you say yes.</p>
        </div>
      </header>
      <Lines>
        {mine.length > 0 && <Group title="Waiting for you" />}
        {mine.map((card) => line(card, "you", named(card), <When iso={card.created_at} now={now} />))}
        {going.length > 0 && <Group title="Sending" />}
        {going.map((card) =>
          line(
            card,
            "held",
            `${letterKind(card.action_type)}, ${card.status === "held" ? "you can still undo this" : "on its way"}`,
            "Now",
          ),
        )}
        {done.length > 0 && <Group title="Decided" />}
        {done.map((card) => {
          const outcome = OUTCOMES[card.status]!;
          const said = aside.has(card.id) && card.status === "rejected" ? "put aside" : outcome.text;
          const yours = card.status === "executed" && card.delivered_via === "stub";
          return line(
            card,
            outcome.mark,
            `${named(card, null)}, ${yours ? "approved for you to send" : said}`,
            <When iso={card.decided_at} now={now} />,
          );
        })}
      </Lines>
      {all.size === 0 && (
        <div className="empty">
          <p>Write a pitch from a lead, or answer a client, and it waits here for your yes.</p>
          <Link className="btn" href="/leads">
            See your leads
          </Link>
        </div>
      )}
    </>
  );
}
