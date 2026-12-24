"use client";

import Link from "next/link";
import { useState } from "react";
import { Door } from "@/components/door/door";
import { API_URL } from "@/lib/api";
import { firstName } from "@/lib/words";
import { Turnstile } from "./turnstile";

type Stage = "form" | "sending" | "sent";

/**
 * The one page a stranger sees. It says nothing about what happens behind it.
 *
 * Sending saves the message and answers at once; the agent reads it
 * afterwards, on the freelancer's side. How that goes is theirs to see, not
 * the sender's.
 */
export function IntakeForm({
  account,
  freelancer,
  siteKey,
}: {
  account: string;
  freelancer: { name: string; title: string | null };
  /** Set when the api asks for Cloudflare's check. */
  siteKey?: string;
}) {
  const [stage, setStage] = useState<Stage>("form");
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState({ contact_name: "", contact_email: "", message: "" });
  // The honeypot, and Cloudflare's token with a count of the widgets used up.
  const [referral, setReferral] = useState("");
  const [token, setToken] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const first = firstName(freelancer.name);
  const sent = stage === "sent";

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    setStage("sending");
    setError(null);
    try {
      const response = await fetch(`${API_URL}/intake/${account}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...form, referral_code: referral, turnstile_token: token }),
      });
      if (!response.ok) throw new Error(await refusal(response));
      setStage("sent");
    } catch (err) {
      setError((err as Error).message);
      setStage("form");
      // The token is spent whether or not the message was taken.
      setToken(null);
      setAttempt((n) => n + 1);
    }
  }

  const set = (key: keyof typeof form) => (event: { target: { value: string } }) =>
    setForm({ ...form, [key]: event.target.value });

  return (
    <Door
      wide
      person={freelancer}
      panel={{
        lines: sent ? ["That’s with", `${first} now.`] : [`Tell ${first}`, "what you need."],
        marks: ["You write", `${first} reads it`, "You hear back"],
        at: sent ? 1 : 0,
      }}
    >
      {sent ? (
        <>
          <h1 className="title">Sent</h1>
          <p role="status">
            Nothing is answered automatically. {first} reads it and writes back to your email. You
            can close this page.
          </p>
        </>
      ) : (
        <>
          <h1 className="title">Your project</h1>
          <p>What the work is, roughly when, and a budget if you have one.</p>
          <form onSubmit={submit}>
            <div className="fields">
              <div className="box">
                <label htmlFor="intake-name">Your name</label>
                <input
                  id="intake-name"
                  className="input"
                  value={form.contact_name}
                  onChange={set("contact_name")}
                  placeholder="Priya Shah"
                  maxLength={100}
                  autoComplete="name"
                  required
                />
              </div>
              <div className="box">
                <label htmlFor="intake-email">Your email</label>
                <input
                  id="intake-email"
                  className="input"
                  type="email"
                  pattern="[^@\s]+@[^@\s]+\.[^@\s]+"
                  value={form.contact_email}
                  onChange={set("contact_email")}
                  placeholder="priya@example.com"
                  maxLength={254}
                  autoComplete="email"
                  required
                />
              </div>
              <div className="box wide">
                <label htmlFor="intake-message">What do you need?</label>
                <textarea
                  id="intake-message"
                  className="input"
                  value={form.message}
                  onChange={set("message")}
                  placeholder="We run a small design agency and our client invoicing is still in spreadsheets."
                  minLength={20}
                  maxLength={5000}
                  required
                />
              </div>
            </div>

            {/* People never see or reach this; programs that fill every field do. */}
            <div aria-hidden="true" className="honey">
              <input
                name="referral_code"
                tabIndex={-1}
                autoComplete="off"
                value={referral}
                onChange={(e) => setReferral(e.target.value)}
              />
            </div>

            {siteKey && <Turnstile key={attempt} siteKey={siteKey} onToken={setToken} />}

            {error && (
              <p className="set-say bad" role="alert">
                That didn&rsquo;t go through. {error}
              </p>
            )}
            <div className="door-actions">
              <button
                className="btn yes"
                disabled={stage === "sending" || (siteKey !== undefined && token === null)}
              >
                {stage === "sending" ? "Sending" : `Send to ${first}`}
              </button>
            </div>
          </form>
        </>
      )}
      <div className="door-ends">
        <span>
          Made with Clockwork, which keeps what you send for {first}.{" "}
          <Link href="/privacy">Privacy</Link>
        </span>
      </div>
    </Door>
  );
}

/** What the api said was wrong, in its own words when it has some. */
async function refusal(response: Response): Promise<string> {
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  if (typeof body?.detail === "string") return body.detail;
  if (response.status === 422) return "Please check what you typed and try again.";
  return "Please try again in a moment.";
}
