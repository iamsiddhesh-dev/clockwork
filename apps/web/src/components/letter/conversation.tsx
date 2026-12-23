"use client";

import type { Message } from "@/lib/api";
import { firstName } from "@/lib/words";
import { RichText } from "@/components/rich-text";
import { useShell } from "@/components/shell/shell-context";
import { When } from "@/components/when";

/** What was said, the latest first. */
export function Conversation({
  title,
  messages,
  name,
}: {
  title: string;
  messages: Message[];
  name: string | null;
}) {
  const { summary } = useShell();
  if (!messages.length) return null;
  return (
    <>
      <h2 className="group">{title}</h2>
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
  );
}
