"use client";

import { useActionState, useState } from "react";
import { accessToken, forgetToken } from "@/lib/account";
import { api, type AccountRecord } from "@/lib/api";
import { saved } from "@/lib/profile-save";
import { keepWorkspace, signOut } from "@/lib/session-actions";
import { Section } from "./section";

/**
 * Who this workspace belongs to, and the two ways out of it. Logging out keeps
 * everything for the next sign-in; deleting removes the workspace and the
 * sign-in with it, and nobody can undo it.
 */
export function AccountSection({ account }: { account: AccountRecord | null }) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const demo = account?.anonymous ?? false;

  async function logOut() {
    setBusy(true);
    await saved();
    forgetToken();
    await signOut();
  }

  async function remove() {
    setBusy(true);
    setError(null);
    try {
      await api.deleteAccount(await accessToken());
      // Only after the server confirms: signing out first and then failing
      // would leave the workspace alive with nobody signed in to it.
      forgetToken();
      await signOut();
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <Section
      id="account"
      title="Account"
      about="Deleting removes your clients, quotes and invoices for good."
    >
      {!account ? (
        <p className="set-say bad">Couldn&rsquo;t read your account: the agent didn&rsquo;t answer.</p>
      ) : demo ? (
        <KeepWorkspace />
      ) : account.email ? (
        <p className="set-say">
          Signed in as <strong>{account.email}</strong>.
        </p>
      ) : null}

      {asking ? (
        <div className="set-act" role="group" aria-label="Delete account">
          <button type="button" className="btn danger" disabled={busy} onClick={remove}>
            {busy ? "Deleting" : "Delete everything"}
          </button>
          {/* Where "Delete account" was, and focused: a second press keeps it. */}
          <button
            type="button"
            className="btn quiet"
            autoFocus
            disabled={busy}
            onClick={() => setAsking(false)}
          >
            Keep my account
          </button>
          <p>This cannot be undone.</p>
        </div>
      ) : (
        <div className="set-act">
          <button type="button" className="btn" disabled={busy} onClick={logOut}>
            Log out
          </button>
          <button type="button" className="btn quiet" onClick={() => setAsking(true)}>
            Delete account
          </button>
          {demo && <p>The demo has no email to sign back in with.</p>}
        </div>
      )}
      {error && <p className="set-say bad">{error}</p>}
    </Section>
  );
}

/** The demo is an anonymous sign-in. Adding an email keeps its workspace:
 *  Supabase sends a link, and once it is clicked this is an ordinary account
 *  with the same id. */
function KeepWorkspace() {
  const [state, action, pending] = useActionState(keepWorkspace, null);
  if (state?.sent) {
    return (
      <p className="set-say" role="status">
        Sent a link to <strong>{state.sent}</strong>. Open it to keep this workspace.
      </p>
    );
  }
  return (
    <>
      <p className="set-say">
        You&rsquo;re in the demo, which is deleted after 30 days unopened. Add your email to keep this
        workspace and sign back in later.
      </p>
      <form action={action} className="add-row">
        <input
          className="input"
          name="email"
          type="email"
          autoComplete="email"
          required
          placeholder="you@studio.com"
          aria-label="Email"
        />
        <button type="submit" className="btn" disabled={pending}>
          {pending ? "Sending" : "Keep this workspace"}
        </button>
      </form>
      {state?.error && <p className="set-say bad">{state.error}</p>}
    </>
  );
}
