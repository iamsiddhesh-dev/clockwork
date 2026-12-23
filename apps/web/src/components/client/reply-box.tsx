"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { stepLabel } from "@/lib/humanize";
import { outcomeOf, useWork } from "@/lib/use-work";

/**
 * Where an answer that did not come by email goes in.
 *
 * Answers to mail sent from a connected Gmail arrive by themselves. Anything
 * else reaches the freelancer wherever they applied from, and pasting it here
 * saves it to the conversation and wakes the agent to draft the next reply.
 */
export function ReplyBox({ threadId }: { threadId: string }) {
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const [body, setBody] = useState("");
  const [said, setSaid] = useState<string | null>(null);
  const { working, track } = useWork(setSaid);
  const progress = working.reply;
  const sending = progress !== undefined;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!body.trim()) return;
    setSaid(null);
    await track("reply", "Saving", async ({ follow, say }) => {
      const { run_id } = await api.logReply(await accessToken(), threadId, body);
      setBody("");
      setOpen(false);
      say("Reading it");
      router.refresh();
      const { run } = await follow(run_id, (event) => {
        if (event.kind === "tool_result") say(stepLabel(event.tool_name));
      });
      if (run.status === "failed") setSaid("Saved, but the agent couldn’t draft a reply. See Activity.");
      else if (run.status === "running") setSaid("Saved. The agent is still on it.");
      else setSaid(`Saved. ${outcomeOf(run)}`);
      router.refresh();
    });
  }

  return (
    <div className="reply">
      {open ? (
        <form onSubmit={submit}>
          <label htmlFor="reply">What they sent you, somewhere other than your Gmail</label>
          <textarea
            id="reply"
            className="field"
            autoFocus
            rows={5}
            value={body}
            disabled={sending}
            onChange={(e) => setBody(e.target.value)}
            onKeyDown={(e) => {
              if (e.key !== "Escape") return;
              e.stopPropagation();
              setOpen(false);
            }}
          />
          <div className="acts">
            <button className="btn ink" disabled={sending || !body.trim()}>
              Add reply
            </button>
            <button type="button" className="btn quiet" onClick={() => setOpen(false)}>
              Cancel
            </button>
          </div>
        </form>
      ) : (
        <button type="button" className="btn" disabled={sending} onClick={() => setOpen(true)}>
          Add a reply they sent elsewhere
        </button>
      )}
      {(progress ?? said) && <p role="status">{progress ?? said}</p>}
    </div>
  );
}
