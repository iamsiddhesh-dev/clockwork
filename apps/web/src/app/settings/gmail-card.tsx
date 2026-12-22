"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, type MailboxState, type Suppression } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { Card, SectionHead } from "@/components/ui";
import { LocalTime } from "@/components/local-time";

const text = { margin: "8px 0 0", fontSize: 13.5, lineHeight: 1.6, color: "var(--dim)", maxWidth: "62ch" };

/** What came of a trip to Google (auth/gmail/callback). */
const OUTCOMES: Record<string, { tone: string; text: string }> = {
  connected: { tone: "var(--ok)", text: "Gmail is connected." },
  cancelled: { tone: "var(--warn)", text: "Gmail wasn’t connected: the request was cancelled." },
  permissions: {
    tone: "var(--bad)",
    text: "Clockwork needs both Gmail permissions. Try again and allow both.",
  },
  failed: { tone: "var(--bad)", text: "Gmail wasn’t connected. Try again." },
};

/** What happens to mail, said where the connection is made (Google asks for
 *  this, the last sentence word for word). */
function WhatIsRead() {
  return (
    <p style={{ ...text, fontSize: 12.5, color: "var(--quiet)" }}>
      Clockwork reads the answers to messages it sent from this account, puts each on its
      conversation and drafts your reply. To tell them apart it looks at the sender and headers of
      new mail; it doesn&rsquo;t open or keep anything else. A client&rsquo;s email is only given to
      models on Groq or OpenRouter that don&rsquo;t train on it. Replies it has saved stay on their
      conversations after you disconnect. Use of information received from Google APIs adheres to
      the{" "}
      <a
        href="https://developers.google.com/terms/api-services-user-data-policy"
        style={{ textDecoration: "underline" }}
      >
        Google API Services User Data Policy
      </a>
      , including the Limited Use requirements.
    </p>
  );
}

/** The Gmail account approved messages go out from, and replies are read in. */
export function GmailCard({
  state,
  demo,
  outcome,
}: {
  /** Null when the API could not be reached. */
  state: MailboxState | null;
  demo: boolean;
  outcome?: string;
}) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [asked, setAsked] = useState(false);
  const mailbox = state?.mailbox ?? null;
  const notice = outcome ? OUTCOMES[outcome] : undefined;

  async function connect() {
    setBusy(true);
    setError(null);
    try {
      const { url } = await api.connectMailbox(await accessToken());
      window.location.assign(url); // stays busy: the page is leaving
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  async function check() {
    setBusy(true);
    setError(null);
    try {
      await api.checkMailbox(await accessToken());
      setAsked(true);
      router.refresh();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function disconnect() {
    setBusy(true);
    setError(null);
    try {
      await api.disconnectMailbox(await accessToken());
      router.replace("/settings");
      router.refresh();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card pad={26} style={{ maxWidth: 760 }}>
      <SectionHead title="Gmail" />
      {notice && (
        <p role="status" style={{ ...text, color: notice.tone }}>
          {notice.text}
        </p>
      )}

      {!state ? (
        <p style={{ ...text, color: "var(--warn)" }}>Couldn&rsquo;t check your Gmail connection.</p>
      ) : mailbox ? (
        <>
          <p style={text}>
            Messages you approve go out from{" "}
            <strong style={{ color: "var(--ink)" }}>{mailbox.email}</strong>.
          </p>
          {mailbox.status === "lapsed" ? (
            <p role="alert" style={{ ...text, color: "var(--bad)" }}>
              Google no longer accepts this connection. Nothing is sent or read until you reconnect.
            </p>
          ) : (
            <p className="cw-mono" style={{ margin: "10px 0 0", fontSize: 12, color: "var(--quiet)" }}>
              {mailbox.sent_today} of {mailbox.daily_cap} sent in the last 24 hours
              {mailbox.checked_at && (
                <>
                  {" "}
                  · replies last checked <LocalTime iso={mailbox.checked_at} />
                </>
              )}
            </p>
          )}
          {asked && (
            <p role="status" style={text}>
              Checking. A new reply appears on its conversation, with a draft in Approvals.
            </p>
          )}
          <WhatIsRead />
        </>
      ) : demo ? (
        <p style={text}>The demo can&rsquo;t send email. Approving a message only records it.</p>
      ) : state.available ? (
        <>
          <p style={text}>
            Connect Gmail and the messages you approve go out from your own address. Until then,
            approving records a message and you send it yourself. Only Google accounts this
            deployment is set up for can connect.
          </p>
          <WhatIsRead />
        </>
      ) : (
        <p style={text}>
          Gmail isn&rsquo;t set up on this deployment. Approving records a message and you send it
          yourself.
        </p>
      )}

      <div className="cw-row" style={{ marginTop: 16, gap: 10 }}>
        {state?.available && !demo && mailbox?.status !== "connected" && (
          <button className="cw-btn cw-btn-primary" disabled={busy} onClick={connect}>
            {mailbox ? "Reconnect Gmail" : "Connect Gmail"}
          </button>
        )}
        {mailbox?.status === "connected" && (
          <button className="cw-btn" disabled={busy} onClick={check}>
            Check for replies
          </button>
        )}
        {mailbox && (
          <button className="cw-btn" disabled={busy} onClick={disconnect}>
            Disconnect
          </button>
        )}
      </div>
      {error && <p style={{ margin: "10px 0 0", fontSize: 12.5, color: "var(--bad)" }}>{error}</p>}
    </Card>
  );
}

/** Who is not to get email, by the link in a message or added here. */
export function OptOutCard({ people }: { people: Suppression[] }) {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function change(act: (token: string) => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await act(await accessToken());
      setEmail("");
      router.refresh();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card pad={26} style={{ maxWidth: 760 }}>
      <SectionHead title="Don’t email" />
      <p style={text}>
        Every message sent from Gmail carries an opt-out link. People who use it are added here, and
        nothing more can be approved to them.
      </p>
      {people.length > 0 && (
        <ul style={{ listStyle: "none", margin: "14px 0 0", padding: 0 }}>
          {people.map((person) => (
            <li
              key={person.id}
              className="cw-row"
              style={{ gap: 12, padding: "10px 0", borderTop: "1px solid var(--rim)" }}
            >
              <span style={{ flex: 1, minWidth: 0, fontSize: 13.5, overflowWrap: "anywhere" }}>
                {person.email}
              </span>
              <span style={{ fontSize: 12, color: "var(--quiet)" }}>
                {person.reason === "opt_out" ? "Opted out" : "Added by you"}
              </span>
              <button
                className="cw-btn cw-btn-sm"
                disabled={busy}
                aria-label={`Remove ${person.email}`}
                onClick={() => change((token) => api.removeSuppression(token, person.id))}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      <form
        className="cw-row"
        style={{ marginTop: 14, gap: 10 }}
        onSubmit={(event) => {
          event.preventDefault();
          void change((token) => api.addSuppression(token, email));
        }}
      >
        <input
          className="cw-input"
          style={{ flex: "0 1 260px" }}
          type="email"
          required
          aria-label="Email address not to write to"
          placeholder="client@company.com"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <button className="cw-btn" disabled={busy || !email.trim()}>
          Add
        </button>
      </form>
      {error && <p style={{ margin: "10px 0 0", fontSize: 12.5, color: "var(--bad)" }}>{error}</p>}
    </Card>
  );
}
