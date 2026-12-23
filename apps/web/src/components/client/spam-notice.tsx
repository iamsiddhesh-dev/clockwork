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
    await track("spam", "Saving", async ({ follow, say }) => {
      const { run_id } = await api.notSpam(await accessToken(), threadId);
      say("Reading it");
      await follow(run_id, (event) => {
        if (event.kind === "tool_result") say(stepLabel(event.tool_name));
      });
      router.refresh();
    });
  }

  return (
    <div className="panel">
      <h2>This looks like spam</h2>
      <p>{reason} Nothing was drafted and no deal was made.</p>
      <div className="acts">
        <button type="button" className="btn" onClick={answer} disabled={progress !== undefined}>
          Not spam, draft a reply
        </button>
        {progress && <span role="status">{progress}</span>}
      </div>
      {error && <p className="wrong">{error}</p>}
    </div>
  );
}
