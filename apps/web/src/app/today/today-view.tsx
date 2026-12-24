"use client";

import Link from "next/link";
import type { Approval, Need, Today } from "@/lib/api";
import { cleanText } from "@/lib/humanize";
import { daysLate } from "@/lib/when";
import { amountText, howMany, letterKind } from "@/lib/words";
import { Group, Line, Lines, type LineMark } from "@/components/lines";
import { LettersRefresh } from "@/components/live-refresh";
import { useDecisions } from "@/components/shell/decisions";
import { Title } from "@/components/title";
import { When } from "@/components/when";
import { FirstDay } from "./first-day";

/** How one thing that needs you reads, and where it is dealt with. */
function needLine(need: Need, now: string) {
  const about = need.about ? `, ${need.about}` : "";
  const talk = need.thread_id ? `/clients/${need.thread_id}` : "/clients";
  const owed = need.thread_id ? `/money/${need.thread_id}` : "/money";
  switch (need.kind) {
    case "letter":
      return {
        mark: "you" as LineMark,
        what: `${letterKind(need.action_type, need.count)}${about}`,
        href: `/today/${need.id}`,
      };
    case "undelivered":
      return {
        mark: "bad" as LineMark,
        what: `${letterKind(need.action_type)} couldn’t be sent${about}`,
        href: `/today/${need.id}`,
      };
    case "answer":
      return { mark: "you" as LineMark, what: `Wrote to you${about}`, href: talk };
    case "spam":
      return { mark: "you" as LineMark, what: "An enquiry that looks like spam", href: talk };
    case "late":
      return {
        mark: "you" as LineMark,
        what: `${need.about ?? "An invoice"} is late, and no reminder is set`,
        href: owed,
        late: need.since ? `${howMany(daysLate(need.since, now), "day").toLowerCase()} late` : undefined,
      };
    case "to_invoice":
      return { mark: "you" as LineMark, what: `Said yes, not invoiced yet${about}`, href: owed };
    case "mailbox":
      return {
        mark: "bad" as LineMark,
        name: "Gmail",
        what: "Stopped working. Connect it again",
        href: "/settings#email",
      };
    case "gave_up":
      return {
        mark: "bad" as LineMark,
        name: "The agent",
        what: `${howMany(need.count ?? 1, "job")} stopped after several tries`,
        href: "/activity",
      };
  }
}

const CAN_UNDO = "you can still undo this";

const CHECK_INS: Record<string, string> = {
  follow_up: "Check in",
  quote_chase: "Check in if there is no answer",
  invoice_chase: "Check if it is paid",
};

export function TodayView({ today }: { today: Today }) {
  const { now, needs, working, upcoming, first_day } = today;
  const { statusOf } = useDecisions();

  // Letters decided on a moment ago move at once.
  const status = (id: string, was: Approval["status"]) => statusOf({ id, status: was });
  const waiting = needs.filter((n) => n.kind !== "letter" || status(n.id, "pending") === "pending");
  const leaving = needs.filter((n) => n.kind === "letter" && status(n.id, "pending") === "held");
  const back = working.filter(
    (w) => w.kind === "sending" && status(w.id, w.status as Approval["status"]) === "pending",
  );
  const busy = working.filter((w) => !back.includes(w) && !leaving.some((n) => n.id === w.id));
  const count = waiting.length + back.length;
  const next = upcoming[0];

  if (first_day) {
    return (
      <>
        <LettersRefresh />
        <FirstDay start={first_day} working={busy} now={now} />
      </>
    );
  }

  return (
    <>
      <LettersRefresh />
      <header className="head">
        <div>
          <Title>
            {count === 0 ? "Nothing needs you" : `${howMany(count, "thing")} ${count === 1 ? "needs" : "need"} you`}
          </Title>
          <p className="say">
            {count > 0 ? (
              "The rest runs by itself until you are back."
            ) : next ? (
              <>
                You are caught up. The next check is <When iso={next.due_at} now={now} />.
              </>
            ) : (
              "You are caught up."
            )}
          </p>
        </div>
      </header>
      <Lines>
        {count > 0 && <Group title="Your move" />}
        {back.map((w) => (
          <Line
            key={w.id}
            id={w.id}
            mark="you"
            name={w.name}
            what={letterKind(w.action_type)}
            href={`/today/${w.id}`}
            about={w.id}
          />
        ))}
        {waiting.map((need) => {
          const line = needLine(need, now);
          return (
            <Line
              key={`${need.kind}:${need.id}`}
              id={need.id}
              mark={line.mark}
              name={line.name ?? need.name ?? "Someone new"}
              what={line.what}
              amount={need.fit_score !== null ? `${need.fit_score} fit` : amountText(need.amount, need.currency)}
              when={line.late ?? <When iso={need.since} now={now} />}
              late={Boolean(line.late)}
              href={line.href}
              about={need.kind === "letter" ? need.id : need.thread_id}
            />
          );
        })}
        {busy.length + leaving.length > 0 && <Group title="Happening now" />}
        {leaving.map((need) => (
          <Line
            key={need.id}
            id={need.id}
            mark="held"
            name={need.name ?? "The client"}
            what={`${letterKind(need.action_type, need.count)}, ${CAN_UNDO}`}
            amount={amountText(need.amount, need.currency)}
            when="Now"
            href={`/today/${need.id}`}
            about={need.id}
          />
        ))}
        {busy.map((w) => (
          <Line
            key={w.id}
            id={w.id}
            mark={w.kind === "sending" ? "held" : "agent"}
            name={w.name ?? "The agent"}
            what={
              w.kind === "sending"
                ? `${letterKind(w.action_type)}, ${w.status === "held" ? CAN_UNDO : "on its way"}`
                : cleanText(w.label) || "At work"
            }
            when="Now"
            href={w.kind === "sending" ? `/today/${w.id}` : `/activity/${w.id}`}
            about={w.kind === "sending" ? w.id : w.thread_id}
          />
        ))}
        <Group title="Coming up">
          <Link href="/activity">See what was done</Link>
        </Group>
        {upcoming.map((task) => (
          <Line
            key={task.id}
            id={task.id}
            mark="next"
            name={task.name ?? "Check-in"}
            what={`${CHECK_INS[task.kind] ?? "Check in"}${task.about ? `, ${task.about}` : ""}`}
            amount={amountText(task.amount, task.currency)}
            when={<When iso={task.due_at} now={now} />}
            href={task.thread_id ? `/clients/${task.thread_id}` : null}
            about={task.thread_id}
          />
        ))}
        {upcoming.length === 0 && (
          <Line id="none" mark="next" name="Nothing yet" what="Check-ins appear here once a letter is out" />
        )}
      </Lines>
    </>
  );
}
