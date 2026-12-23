"use client";

import type { MoneyRow } from "@/lib/api";
import { daysLate, shortDay } from "@/lib/when";
import { amountText, howMany, numberWord } from "@/lib/words";
import { Group, Line, Lines, type LineMark } from "@/components/lines";
import { LettersRefresh } from "@/components/live-refresh";
import { Title } from "@/components/title";
import { useInBrowser, When } from "@/components/when";

/** "$4,750", or "$4,750 and €200" when there is more than one currency. */
function total(rows: MoneyRow[]): string {
  const sums = new Map<string, number>();
  for (const row of rows) sums.set(row.currency, (sums.get(row.currency) ?? 0) + row.amount);
  return [...sums].map(([currency, sum]) => amountText(sum, currency)).join(" and ");
}

const ORDINALS = ["first", "second", "third", "fourth", "fifth"];

export function MoneyView({ rows, now }: { rows: MoneyRow[]; now: string }) {
  const inBrowser = useInBrowser();
  const zone = inBrowser ? undefined : "UTC";
  const day = (iso: string) => shortDay(new Date(iso), zone);
  const isLate = (row: MoneyRow) =>
    row.status === "sent" && row.due_at !== null && new Date(row.due_at) < new Date(now);
  const going = (row: MoneyRow) => row.letter_status === "held" || row.letter_status === "approved";

  const owed = rows
    .filter((row) => row.kind === "invoice" && (row.status === "sent" || row.status === "draft"))
    // What is late first, the longest overdue at the top.
    .sort((a, b) => (a.due_at ?? "9").localeCompare(b.due_at ?? "9"));
  const sent = owed.filter((row) => row.status === "sent");
  const late = sent.filter(isLate);
  const quoted = rows.filter((row) => row.kind === "quote");
  const paid = rows.filter((row) => row.status === "paid");

  const quarter = new Date(now);
  quarter.setMonth(Math.floor(quarter.getMonth() / 3) * 3, 1);
  quarter.setHours(0, 0, 0, 0);
  const thisQuarter = paid.filter((row) => new Date(row.paid_at!) >= quarter);

  function said(): string {
    if (!sent.length) {
      if (thisQuarter.length) return `${total(thisQuarter)} came in this quarter.`;
      return rows.length ? "Nothing is owed." : "Quotes and invoices, once a client says yes.";
    }
    const counted = howMany(sent.length, "invoice");
    if (!late.length) {
      const next = sent[0].due_at;
      return next ? `${counted}, the next due ${day(next)}.` : `${counted}, not paid yet.`;
    }
    const first = late[0];
    const days = howMany(daysLate(first.due_at!, now), "day").toLowerCase();
    const head =
      sent.length === 1
        ? `${counted}, ${days} late.`
        : `${counted}, ${numberWord(late.length).toLowerCase()} late.`;
    const reminder = late.find((row) => row.letter_status !== null);
    if (!reminder) return `${head} No reminder is waiting.`;
    const which = ORDINALS[reminder.chase_count] ?? "next";
    return going(reminder)
      ? `${head} The ${which} reminder is on its way.`
      : `${head} The ${which} reminder is ready.`;
  }

  function markOf(row: MoneyRow): LineMark {
    if (row.letter_status === "failed") return "bad";
    if (going(row)) return "held";
    if (row.letter_status === "pending") return "you";
    if (row.status === "paid") return "done";
    if (row.status === "accepted") return "you";
    return "next";
  }

  function whatOf(row: MoneyRow): string {
    if (row.kind === "invoice") return [row.number, row.about].filter(Boolean).join(", ");
    const state = going(row)
      ? "sending"
      : row.status === "draft"
        ? "not sent yet"
        : row.status === "accepted"
          ? "they said yes"
          : row.status === "expired"
            ? "no longer valid"
            : "sent";
    return [row.about ?? "Quote", state].join(", ");
  }

  const line = (row: MoneyRow) => (
    <Line
      key={row.id}
      id={row.id}
      mark={markOf(row)}
      name={row.name ?? "Someone new"}
      what={whatOf(row)}
      amount={amountText(row.amount, row.currency)}
      late={isLate(row)}
      when={
        isLate(row) ? (
          `${howMany(daysLate(row.due_at!, now), "day").toLowerCase()} late`
        ) : row.status === "sent" && row.kind === "invoice" && row.due_at ? (
          `due ${day(row.due_at)}`
        ) : (
          <When iso={row.at} now={now} />
        )
      }
      href={`/money/${row.thread_id}`}
      about={row.thread_id}
    />
  );

  return (
    <>
      <LettersRefresh />
      <header className="head">
        <div>
          <Title>
            {sent.length
              ? `${total(sent)} to collect`
              : rows.length
                ? "Nothing left to collect"
                : "Nothing to collect yet"}
          </Title>
          <p className="say">{said()}</p>
        </div>
      </header>
      <Lines>
        {owed.length > 0 && <Group title="Owed to you" />}
        {owed.map(line)}
        {quoted.length > 0 && <Group title="Quoted" />}
        {quoted.map(line)}
        {paid.length > 0 && <Group title="Paid" />}
        {paid.map(line)}
      </Lines>
      {rows.length === 0 && (
        <div className="empty">
          <p>The first quote you send will show here, then its invoice.</p>
        </div>
      )}
    </>
  );
}
