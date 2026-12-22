"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { stepLabel } from "@/lib/humanize";
import { outcomeOf, useWork } from "@/lib/use-work";

/**
 * Where a client's answer comes back in.
 *
 * Answers to mail sent from a connected Gmail arrive by themselves. Anything
 * else reaches the freelancer wherever they applied from, and pasting it here
 * saves it to the conversation and wakes the agent to qualify the lead and
 * draft the next reply. The message is saved at once; the agent's run is
 * followed from here.
 */
export function ReplyBox({ threadId }: { threadId: string }) {
  const router = useRouter();
  const [body, setBody] = useState("");
  const [done, setDone] = useState<{ tone: "ok" | "warn"; text: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { working, track } = useWork(setError);
  const progress = working.reply;
  const sending = progress !== undefined;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!body.trim()) return;
    setDone(null);
    setError(null);
    await track("reply", "Saving…", async ({ follow, say }) => {
      const { run_id } = await api.logReply(await accessToken(), threadId, body);
      setBody("");
      say("Reading…");
      router.refresh();
      const { run } = await follow(run_id, (event) => {
        if (event.kind === "tool_result") say(`${stepLabel(event.tool_name)}…`);
      });
      if (run.status === "failed") {
        setDone({ tone: "warn", text: "Saved, but the agent couldn’t draft a reply. See Runs." });
      } else if (run.status === "running") {
        setDone({ tone: "ok", text: "Saved. The agent is still on it; a draft will appear in Approvals." });
      } else {
        setDone({ tone: "ok", text: `Saved. ${outcomeOf(run)}` });
      }
      router.refresh();
    });
  }

  return (
    <form onSubmit={submit} className="cw-card" style={{ padding: 22 }}>
      <div className="cw-label">Client replied?</div>
      <p style={{ margin: "8px 0 0", fontSize: 13.5, color: "var(--dim)" }}>
        Answers to email sent from your Gmail arrive by themselves. Paste one that reached you
        another way, and the agent drafts your answer for approval.
      </p>
      <textarea
        className="cw-input"
        aria-label="Client's reply"
        style={{ marginTop: 14, minHeight: 110, resize: "vertical" }}
        value={body}
        onChange={(e) => {
          setBody(e.target.value);
          setDone(null);
        }}
        placeholder="Thanks for reaching out — can you do it in three weeks? Budget is around $4k."
        disabled={sending}
      />
      <div className="cw-row" style={{ marginTop: 14, gap: 12 }}>
        <button className="cw-btn cw-btn-primary" disabled={sending || !body.trim()}>
          Add reply
        </button>
        {sending && <span style={{ fontSize: 12.5, color: "var(--quiet)" }}>{progress}</span>}
        {done && (
          <span style={{ fontSize: 13, color: done.tone === "ok" ? "var(--ok)" : "var(--warn)" }}>
            {done.text}{" "}
            <Link href={done.tone === "ok" ? "/approvals" : "/runs"}>
              {done.tone === "ok" ? "Open Approvals" : "Open Runs"}
            </Link>
          </span>
        )}
        {error && <span style={{ fontSize: 13, color: "var(--bad)" }}>{error}</span>}
      </div>
    </form>
  );
}
