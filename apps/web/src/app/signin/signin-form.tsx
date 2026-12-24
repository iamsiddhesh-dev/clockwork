"use client";

import Link from "next/link";
import { useActionState, useEffect } from "react";
import { Door } from "@/components/door/door";
import { forgetToken } from "@/lib/account";
import { sendMagicLink, startDemo } from "@/lib/session-actions";

export function SignInForm({ message }: { message?: string }) {
  const [link, sendLink, sending] = useActionState(sendMagicLink, null);
  const [demo, openDemo, opening] = useActionState(startDemo, null);
  const busy = sending || opening;

  // Signing out leads here without loading the page afresh, so what this tab
  // still holds is the last person's.
  useEffect(forgetToken, []);

  const tryDemo = (label: string) => (
    <form action={openDemo}>
      <button type="submit" className="btn" disabled={busy}>
        {opening ? "Opening the demo" : label}
      </button>
      {demo?.error && (
        <p className="set-say bad" role="alert">
          {demo.error}
        </p>
      )}
    </form>
  );

  return (
    <Door
      panel={{
        lines: ["It finds the work,", "writes the letters", "and chases invoices.", "You say yes."],
        marks: ["Quote written", "Your yes", "Sent"],
        at: null,
      }}
    >
      {link?.sent ? (
        <>
          <h1 className="title">Check your email</h1>
          <p role="status">
            A sign-in link is on its way to <strong>{link.sent}</strong>. Open it in this browser.
          </p>
          <div className="door-after">{tryDemo("Try the demo while you wait")}</div>
        </>
      ) : (
        <>
          <h1 className="title">Sign in</h1>
          <p>We send a link to your email. No password.</p>
          {message && (
            <p className="set-say bad" role="alert">
              {message}
            </p>
          )}
          <form action={sendLink}>
            <div className="box">
              <label htmlFor="signin-email">Email</label>
              <input
                id="signin-email"
                name="email"
                className="input"
                type="email"
                autoComplete="email"
                autoFocus
                required
                placeholder="you@studio.com"
              />
              {link?.error && (
                <p className="box-wrong" role="alert">
                  {link.error}
                </p>
              )}
            </div>
            <button type="submit" className="btn ink" disabled={busy}>
              {sending ? "Sending" : "Email me a link"}
            </button>
          </form>
          <hr />
          <p>Or look around a workspace that is already in use.</p>
          {tryDemo("Try the demo")}
          <p className="door-ends">
            By going on you agree to the <Link href="/terms">terms</Link>. What is kept, and who sees it,
            is under <Link href="/privacy">privacy</Link>.
          </p>
        </>
      )}
    </Door>
  );
}
