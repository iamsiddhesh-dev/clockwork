"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, type MailboxState } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { useWork } from "@/lib/use-work";
import { whenText } from "@/lib/when";
import { firstName, howMany } from "@/lib/words";
import { useShell } from "./shell/shell-context";

/** Pressed this soon after writing, that is the likelier thing to say. */
const JUST_NOW_MS = 30 * 60 * 1000;

/** Why nothing is new: a letter that only just went, or when the last answer
 *  came. */
function nothingNew(mailbox: NonNullable<MailboxState["mailbox"]>): string {
  const now = new Date().toISOString();
  const { last_letter_at: wrote, last_letter_to: to, last_reply_at: heard, last_reply_from: by } = mailbox;
  const at = (iso: string) => {
    const when = whenText(iso, now);
    return when.includes(":") ? `at ${when}` : when === "Yesterday" ? "yesterday" : `on ${when}`;
  };
  if (wrote && (!heard || wrote > heard) && Date.now() - new Date(wrote).getTime() < JUST_NOW_MS) {
    return `Nothing new yet. You wrote to ${firstName(to)} ${at(wrote)}, and it looks again every few minutes.`;
  }
  if (heard) return `Nothing new. The last email was from ${firstName(by)}, ${at(heard)}.`;
  return "Nothing new. No client has answered by email yet.";
}

/** Looks for replies and says here what came of it. */
export function CheckReplies({ className = "btn" }: { className?: string }) {
  const router = useRouter();
  const { summary, refreshSummary } = useShell();
  const [said, setSaid] = useState<string | null>(null);
  const { working, track } = useWork(setSaid);
  const busy = "mail" in working;

  // Nothing to look in. Settings is where one is connected.
  if (summary && summary.mailbox !== "connected") {
    return summary.demo ? null : (
      <Link className={className} href="/settings#email">
        {summary.mailbox === "lapsed" ? "Reconnect Gmail" : "Connect Gmail"}
      </Link>
    );
  }

  const check = () =>
    track("mail", "Checking Gmail", async ({ follow }) => {
      setSaid(null);
      const { run_id } = await api.checkMailbox(await accessToken());
      const { run } = await follow(run_id);
      if (run.status === "failed") throw new Error("Gmail didn’t answer. Try again in a minute.");
      if (run.status === "running") return setSaid("Still looking. New replies appear here.");
      const count = Number(run.outcome?.match(/^(\d+) new/)?.[1] ?? 0);
      if (count) {
        setSaid(`${howMany(count, "new reply", "new replies")}. A draft answer follows in Approvals.`);
      } else {
        const { mailbox } = await api.getMailbox(await accessToken());
        setSaid(mailbox ? nothingNew(mailbox) : "Gmail is not connected.");
      }
      router.refresh();
      refreshSummary();
    });

  return (
    <div className="check">
      <button type="button" className={className} disabled={busy || !summary} onClick={() => void check()}>
        {busy ? "Checking Gmail" : "Check for replies"}
      </button>
      {said && <p role="status">{said}</p>}
    </div>
  );
}
