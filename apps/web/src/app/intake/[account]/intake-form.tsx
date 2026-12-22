"use client";

import { useState } from "react";
import { API_URL } from "@/lib/api";
import { Logo } from "@/components/shell/icons";
import { Turnstile } from "./turnstile";

type Stage = "form" | "sending" | "sent" | "error";

/**
 * The public side of the second trigger.
 *
 * Everything else in Clockwork is the freelancer's own screens. This is
 * the one page a stranger sees, so it carries none of the app chrome and
 * says nothing about the pipeline behind it.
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
  freelancer: { name: string; title: string | null; positioning: string | null } | null;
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

  const invalid =
    !form.contact_name.trim() ||
    !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(form.contact_email.trim()) ||
    form.message.trim().length < 20 ||
    (siteKey !== undefined && token === null);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (invalid) return;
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
      setStage("error");
      // The token is spent whether or not the message was taken.
      setToken(null);
      setAttempt((n) => n + 1);
    }
  }

  if (stage === "sent") {
    return (
      <Frame freelancer={freelancer}>
        <div className="cw-label">Received</div>
        <h1 className="cw-h1" style={{ marginTop: 12 }}>
          That&rsquo;s with {freelancer?.name?.split(" ")[0] ?? "them"} now.
        </h1>
        <p style={{ margin: "14px 0 0", fontSize: 14.5, lineHeight: 1.6, color: "var(--dim)", maxWidth: "50ch" }}>
          Your message is saved. Nothing is answered automatically:{" "}
          {freelancer?.name?.split(" ")[0] ?? "they"} will read it and get back to you.
        </p>
      </Frame>
    );
  }

  return (
    <Frame freelancer={freelancer}>
      <div className="cw-label">Get in touch</div>
      <h1 className="cw-h1" style={{ marginTop: 12 }}>
        Tell {freelancer?.name?.split(" ")[0] ?? "them"} what you need.
      </h1>
      {freelancer?.positioning && (
        <p style={{ margin: "14px 0 0", fontSize: 14.5, lineHeight: 1.6, color: "var(--dim)", maxWidth: "54ch" }}>
          {freelancer.positioning}
        </p>
      )}

      <form onSubmit={submit} style={{ marginTop: 28, display: "flex", flexDirection: "column", gap: 18 }}>
        <label style={{ display: "block" }}>
          <span style={{ fontSize: 13.5, fontWeight: 600 }}>Your name</span>
          <input
            className="cw-input"
            style={{ marginTop: 8 }}
            value={form.contact_name}
            onChange={(e) => setForm({ ...form, contact_name: e.target.value })}
            placeholder="Priya Shah"
            maxLength={100}
            autoComplete="name"
            disabled={stage === "sending"}
          />
        </label>

        <label style={{ display: "block" }}>
          <span style={{ fontSize: 13.5, fontWeight: 600 }}>Your email</span>
          <input
            className="cw-input"
            style={{ marginTop: 8 }}
            type="email"
            value={form.contact_email}
            onChange={(e) => setForm({ ...form, contact_email: e.target.value })}
            placeholder="priya@example.com"
            maxLength={254}
            autoComplete="email"
            disabled={stage === "sending"}
          />
        </label>

        <label style={{ display: "block" }}>
          <span style={{ fontSize: 13.5, fontWeight: 600 }}>What do you need?</span>
          <span style={{ display: "block", marginTop: 3, fontSize: 12, color: "var(--quiet)", lineHeight: 1.5 }}>
            What the work is, roughly when, and a budget if you have one. Detail here means a
            useful first reply instead of three rounds of questions.
          </span>
          <textarea
            className="cw-input"
            style={{ marginTop: 8, minHeight: 150, resize: "vertical" }}
            value={form.message}
            onChange={(e) => setForm({ ...form, message: e.target.value })}
            placeholder="We run a small design agency and our client invoicing is still in spreadsheets. We'd like to move to Stripe with recurring retainer billing, ideally within a month. Budget is around $5k."
            maxLength={5000}
            disabled={stage === "sending"}
          />
        </label>

        {/* People never see or reach this; programs that fill every field do. */}
        <div aria-hidden="true" style={{ position: "absolute", left: -9999, width: 1, height: 1, overflow: "hidden" }}>
          <input
            name="referral_code"
            tabIndex={-1}
            autoComplete="off"
            value={referral}
            onChange={(e) => setReferral(e.target.value)}
          />
        </div>

        {siteKey && <Turnstile key={attempt} siteKey={siteKey} onToken={setToken} />}

        <div className="cw-row">
          <button className="cw-btn cw-btn-primary" disabled={invalid || stage === "sending"}>
            {stage === "sending" ? "Sending…" : "Send"}
          </button>
          {error && (
            <span role="alert" style={{ fontSize: 13, color: "var(--bad)", flex: "1 1 100%" }}>
              That didn&rsquo;t go through. {error}
            </span>
          )}
        </div>
      </form>
    </Frame>
  );
}

/** What the api said was wrong, in its own words when it has some. */
async function refusal(response: Response): Promise<string> {
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  if (typeof body?.detail === "string") return body.detail;
  if (response.status === 422) return "Please check what you typed and try again.";
  return "Please try again in a moment.";
}

function Frame({
  children,
  freelancer,
}: {
  children: React.ReactNode;
  freelancer: { name: string; title: string | null } | null;
}) {
  return (
    <div style={{ width: "100%", maxWidth: 680, margin: "0 auto", padding: "40px 0" }}>
      <div className="cw-row" style={{ gap: 10, marginBottom: 28 }}>
        <Logo size={24} />
        <div>
          <div style={{ fontSize: 15, fontWeight: 600, letterSpacing: "-0.01em" }}>
            {freelancer?.name ?? "Clockwork"}
          </div>
          {freelancer?.title && (
            <div style={{ fontSize: 12.5, color: "var(--quiet)" }}>{freelancer.title}</div>
          )}
        </div>
      </div>
      <div className="cw-card cw-enter" style={{ padding: "clamp(22px, 4vw, 36px)" }}>
        {children}
      </div>
    </div>
  );
}
