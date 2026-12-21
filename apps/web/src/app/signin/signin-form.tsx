"use client";

import { useActionState } from "react";
import { sendMagicLink, startDemo } from "@/lib/session-actions";
import { Field } from "@/components/fields";

export function SignInForm() {
  const [link, sendLink, sending] = useActionState(sendMagicLink, null);
  const [demo, openDemo, opening] = useActionState(startDemo, null);
  const busy = sending || opening;

  if (link?.sent) {
    return (
      <p style={{ margin: "24px 0 0", fontSize: 14, lineHeight: 1.6, color: "var(--sub)" }}>
        Sent a sign-in link to <strong style={{ color: "var(--ink)" }}>{link.sent}</strong>. Open
        it in this browser to continue.
      </p>
    );
  }

  return (
    <>
      <form action={sendLink} style={{ marginTop: 24 }}>
        <Field label="Email" htmlFor="signin-email" error={link?.error ?? null}>
          <input
            id="signin-email"
            name="email"
            className="cw-input"
            type="email"
            autoComplete="email"
            autoFocus
            required
            placeholder="you@studio.com"
          />
        </Field>

        <button
          type="submit"
          className="cw-btn cw-btn-primary"
          disabled={busy}
          style={{ marginTop: 20, width: "100%", justifyContent: "center" }}
        >
          {sending ? "Sending…" : "Email me a sign-in link"}
        </button>
      </form>

      <hr className="cw-hr" style={{ margin: "26px 0 20px" }} />

      <form action={openDemo}>
        <p style={{ margin: 0, fontSize: 13.5, color: "var(--dim)" }}>
          Just looking? Open a demo workspace with leads, quotes and an overdue invoice already in
          it.
        </p>
        <button
          type="submit"
          className="cw-btn"
          disabled={busy}
          style={{ marginTop: 14, width: "100%", justifyContent: "center" }}
        >
          {opening ? "Opening the demo…" : "Try the demo"}
        </button>
        {demo?.error && (
          <p style={{ margin: "10px 0 0", fontSize: 12.5, color: "var(--bad)" }}>{demo.error}</p>
        )}
      </form>
    </>
  );
}
