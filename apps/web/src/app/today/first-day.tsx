"use client";

import { useSyncExternalStore } from "react";
import type { Today } from "@/lib/api";
import { cleanText } from "@/lib/humanize";
import { readSetupProblems } from "@/lib/setup-problems";
import { howMany } from "@/lib/words";
import { Group, Line, Lines } from "@/components/lines";
import { Title } from "@/components/title";

const never = () => () => {};

/** Today before there is anyone to write to: what to do first. */
export function FirstDay({
  start,
  working,
}: {
  start: NonNullable<Today["first_day"]>;
  working: Today["working"];
  now: string;
}) {
  const problems = useSyncExternalStore(never, readSetupProblems, () => "");
  const { leads, strong } = start;
  return (
    <>
      <header className="head">
        <div>
          <Title>{leads ? "Your first leads are in" : "Ready when you are"}</Title>
          <p className="say">
            {leads
              ? `${howMany(leads, "posting")} read. ${strong ? `${howMany(strong, "is", "are")} a good fit.` : "None is a clear fit yet."}`
              : "Leads and enquiries appear here as they come in."}
          </p>
        </div>
      </header>
      {problems && (
        <p className="problem" role="status">
          {problems}
        </p>
      )}
      <Lines>
        {working.length > 0 && <Group title="Happening now" />}
        {working.map((w) => (
          <Line
            key={w.id}
            id={w.id}
            mark="agent"
            name={w.name ?? "The agent"}
            what={cleanText(w.label) || "At work"}
            when="Now"
            href={`/activity/${w.id}`}
          />
        ))}
        <Group title="Good to do first" />
        <Line
          id="leads"
          mark="you"
          name={strong ? howMany(strong, "lead") : "Leads"}
          what={
            strong
              ? "They fit your work. Write the first pitch"
              : leads
                ? "Look through them, or fetch more"
                : "Fetch the job boards"
          }
          href="/leads"
        />
        {start.mailbox_available && (
          <Line
            id="gmail"
            mark={start.mailbox_connected ? "done" : "you"}
            name="Gmail"
            what={
              start.mailbox_connected ? "Connected" : "Connect it, so letters go out from your address"
            }
            href="/settings#email"
          />
        )}
        <Line
          id="intake"
          mark="you"
          name="Intake link"
          what="Share it, and enquiries arrive here"
          href="/settings#intake"
        />
      </Lines>
    </>
  );
}
