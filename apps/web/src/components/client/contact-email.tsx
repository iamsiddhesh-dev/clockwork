"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { accessToken } from "@/lib/account";

/** The address this conversation's messages go to. A pitched client has none
 *  until they answer, so it can be filled in here. */
export function ContactEmail({ threadId, email }: { threadId: string; email: string | null }) {
  const router = useRouter();
  const [draft, setDraft] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.setContactEmail(await accessToken(), threadId, draft?.trim() || null);
      setDraft(null);
      router.refresh();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <h3>Email</h3>
      {draft === null ? (
        <>
          <p>{email ?? "None on file."}</p>
          <button type="button" className="btn" onClick={() => setDraft(email ?? "")}>
            {email ? "Change" : "Add an address"}
          </button>
        </>
      ) : (
        <form onSubmit={save}>
          <input
            className="field"
            type="email"
            autoFocus
            aria-label="Client’s email"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== "Escape") return;
              event.stopPropagation();
              setDraft(null);
            }}
          />
          <div className="acts">
            <button className="btn ink" disabled={busy}>
              Save
            </button>
            <button type="button" className="btn quiet" disabled={busy} onClick={() => setDraft(null)}>
              Cancel
            </button>
          </div>
          {error && <p className="wrong">{error}</p>}
        </form>
      )}
    </div>
  );
}
