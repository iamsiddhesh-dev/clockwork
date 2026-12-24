"use client";

import Link from "next/link";
import type { ClientRow } from "@/lib/api";
import { clientLine, FINISHED, NEEDS_YOU } from "@/lib/lists";
import { shortDay } from "@/lib/when";
import { amountText, howMany, numberWord } from "@/lib/words";
import { CheckReplies } from "@/components/check-replies";
import { Group, Line, Lines } from "@/components/lines";
import { LettersRefresh } from "@/components/live-refresh";
import { Title } from "@/components/title";
import { useInBrowser, When } from "@/components/when";

export function ClientsView({ rows, now }: { rows: ClientRow[]; now: string }) {
  const inBrowser = useInBrowser();
  const day = (iso: string) => shortDay(new Date(iso), inBrowser ? undefined : "UTC");

  const open = rows.filter((row) => !FINISHED.includes(row.state));
  const finished = rows.filter((row) => FINISHED.includes(row.state));
  const needs = rows.filter((row) => NEEDS_YOU.includes(row.state)).length;
  const waiting = needs
    ? `${numberWord(needs).toLowerCase()} ${needs === 1 ? "needs" : "need"} you`
    : "none waiting";

  const line = (row: ClientRow) => {
    const { mark, what } = clientLine(row, now, day);
    return (
      <Line
        key={row.id}
        id={row.id}
        mark={mark}
        name={row.name ?? "Someone new"}
        what={what}
        amount={row.amount === null ? "Not priced" : amountText(row.amount, row.currency)}
        when={<When iso={row.at} now={now} />}
        href={`/clients/${row.id}`}
        about={row.id}
      />
    );
  };

  return (
    <>
      <LettersRefresh />
      <header className="head">
        <div>
          <Title>{rows.length ? `${howMany(rows.length, "client")}, ${waiting}` : "No clients yet"}</Title>
          <p className="say">
            {rows.length
              ? "What was said, quoted and owed, one client at a time."
              : "Everyone you talk to ends up here."}
          </p>
        </div>
        <CheckReplies />
      </header>
      <Lines>
        {open.length > 0 && <Group title="Open" />}
        {open.map(line)}
        {finished.length > 0 && <Group title="Finished" />}
        {finished.map(line)}
      </Lines>
      {rows.length === 0 && (
        <div className="empty">
          <p>People who fill in your intake link or answer a pitch appear on this page.</p>
          <Link className="btn" href="/settings#intake">
            Get your intake link
          </Link>
        </div>
      )}
    </>
  );
}
