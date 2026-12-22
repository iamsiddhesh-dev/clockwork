"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { stepLabel } from "@/lib/humanize";
import { useWork } from "@/lib/use-work";

/** A message from the intake form that was judged spam: kept, not answered.
 *  The judgement can be wrong, so it can be overruled here. */
export function SpamNotice({ threadId, reason }: { threadId: string; reason: string }) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const { working, track } = useWork(setError);
  const progress = working.spam;

  async function answer() {
    setError(null);
    await track("spam", "Saving…", async ({ follow, say }) => {
      const { run_id } = await api.notSpam(await accessToken(), threadId);
      say("Reading…");
      await follow(run_id, (event) => {
        if (event.kind === "tool_result") say(`${stepLabel(event.tool_name)}…`);
      });
      router.refresh();
    });
  }

  return (
    <div className="cw-card" style={{ padding: 22 }}>
      <div className="cw-label" style={{ color: "var(--warn)" }}>Likely spam</div>
      <p style={{ margin: "8px 0 0", fontSize: 13.5, lineHeight: 1.6, color: "var(--dim)" }}>
        {reason} Nothing was drafted and no deal was made.
      </p>
      <div className="cw-row" style={{ marginTop: 14, gap: 12 }}>
        <button className="cw-btn" onClick={answer} disabled={progress !== undefined}>
          Not spam, draft a reply
        </button>
        {progress && <span style={{ fontSize: 12.5, color: "var(--quiet)" }}>{progress}</span>}
        {error && <span style={{ fontSize: 13, color: "var(--bad)" }}>{error}</span>}
      </div>
    </div>
  );
}
