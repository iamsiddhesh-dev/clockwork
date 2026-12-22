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

  if (draft === null) {
    return (
      <>
        {email ?? "no email on file"}{" "}
        <button
          type="button"
          onClick={() => setDraft(email ?? "")}
          style={{
            font: "inherit",
            color: "inherit",
            background: "none",
            border: 0,
            padding: 0,
            textDecoration: "underline",
            cursor: "pointer",
          }}
        >
          {email ? "Change" : "Add email"}
        </button>
      </>
    );
  }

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
    <form onSubmit={save} className="cw-row" style={{ gap: 8 }}>
      <input
        className="cw-input"
        style={{ flex: "0 1 260px" }}
        type="email"
        autoFocus
        aria-label="Client's email"
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
      />
      <button className="cw-btn cw-btn-sm" disabled={busy}>
        Save
      </button>
      <button type="button" className="cw-btn cw-btn-sm" disabled={busy} onClick={() => setDraft(null)}>
        Cancel
      </button>
      {error && <span style={{ color: "var(--bad)" }}>{error}</span>}
    </form>
  );
}
