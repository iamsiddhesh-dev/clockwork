"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { CheckReplies } from "@/components/check-replies";
import { LocalTime } from "@/components/local-time";
import { useShell } from "@/components/shell/shell-context";
import { accessToken } from "@/lib/account";
import { api, type MailboxState } from "@/lib/api";
import { Entry, Section } from "./section";

/** What came of a trip to Google (auth/gmail/callback). */
const OUTCOMES: Record<string, { bad?: boolean; text: string }> = {
  connected: { text: "Gmail is connected." },
  cancelled: { bad: true, text: "Gmail wasn’t connected: the request was cancelled." },
  permissions: { bad: true, text: "Clockwork needs both Gmail permissions. Try again and allow both." },
  failed: { bad: true, text: "Gmail wasn’t connected. Try again." },
};

/** What happens to mail, said where the connection is made (Google asks for
 *  this, the last sentence word for word). */
function WhatIsRead() {
  return (
    <p className="set-small">
      Clockwork reads the answers to messages it sent from this account, puts each on its
      conversation and drafts your reply. To tell them apart it looks at the sender and headers of
      new mail; it doesn&rsquo;t open or keep anything else. A client&rsquo;s email is only given to
      models on Groq or OpenRouter that don&rsquo;t train on it. Replies it has saved stay on their
      conversations after you disconnect. Use of information received from Google APIs adheres to
      the{" "}
      <a href="https://developers.google.com/terms/api-services-user-data-policy">
        Google API Services User Data Policy
      </a>
      , including the Limited Use requirements.
    </p>
  );
}

/** The Gmail account approved messages go out from, and replies are read in. */
export function EmailSection({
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
  const { refreshSummary } = useShell();
  const [busy, setBusy] = useState(false);
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mailbox = state?.mailbox ?? null;
  const notice = outcome ? OUTCOMES[outcome] : undefined;
  const lapsed = mailbox?.status === "lapsed";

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

  // Asked first: Google would have to be asked again to take it back.
  async function disconnect() {
    setBusy(true);
    setError(null);
    try {
      await api.disconnectMailbox(await accessToken());
      setAsking(false);
      router.replace("/settings", { scroll: false });
      router.refresh();
      refreshSummary();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const connectButton = (label: string) =>
    state?.available && !demo ? (
      <button type="button" className="btn" disabled={busy} onClick={connect}>
        {label}
      </button>
    ) : null;

  return (
    <Section id="email" title="Email" about="Letters go out from this address, and answers are read from it.">
      {notice && (
        <p role="status" className={notice.bad ? "set-say bad" : "set-say"}>
          {notice.text}
        </p>
      )}
      {!state ? (
        <p className="set-say bad">Couldn&rsquo;t check your Gmail connection.</p>
      ) : mailbox ? (
        <>
          <Entry
            mark={lapsed ? "bad" : "done"}
            note={lapsed ? undefined : `${mailbox.sent_today} of ${mailbox.daily_cap} sent in 24 hours`}
            action={
              asking ? null : (
                <>
                  {lapsed && connectButton("Reconnect")}
                  <button type="button" className="btn" onClick={() => setAsking(true)}>
                    Disconnect
                  </button>
                </>
              )
            }
          >
            {mailbox.email}
          </Entry>
          {asking && (
            <div className="set-act" role="group" aria-label="Disconnect Gmail">
              <button type="button" className="btn danger" disabled={busy} onClick={disconnect}>
                Disconnect Gmail
              </button>
              <button type="button" className="btn quiet" autoFocus onClick={() => setAsking(false)}>
                Keep it connected
              </button>
              <p>Nothing is sent or read until you connect again.</p>
            </div>
          )}
          {lapsed ? (
            <p role="alert" className="set-say bad">
              Google no longer accepts this connection. Nothing is sent or read until you reconnect.
            </p>
          ) : (
            <div className="set-act">
              <CheckReplies />
              {mailbox.checked_at && (
                <p>
                  Last looked <LocalTime iso={mailbox.checked_at} />
                </p>
              )}
            </div>
          )}
          <WhatIsRead />
        </>
      ) : demo ? (
        <Entry mark="next" note="Demo">
          The demo can&rsquo;t send email. Approving a letter only records it.
        </Entry>
      ) : state.available ? (
        <>
          <Entry mark="next" action={connectButton("Connect")}>
            Not connected
          </Entry>
          <p className="set-say">
            Until it is, approving records a letter and you send it yourself. Only Google accounts
            this deployment is set up for can connect.
          </p>
          <WhatIsRead />
        </>
      ) : (
        <Entry mark="next">
          Gmail isn&rsquo;t set up on this deployment. Approving records a letter and you send it
          yourself.
        </Entry>
      )}
      {error && <p className="set-say bad">{error}</p>}
    </Section>
  );
}
