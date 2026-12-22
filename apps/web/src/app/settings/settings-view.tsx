"use client";

import { useActionState, useState, useSyncExternalStore } from "react";
import { api, type AccountRecord, type Profile } from "@/lib/api";
import { accessToken, forgetToken } from "@/lib/account";
import { keepWorkspace, signOut } from "@/lib/session-actions";
import { ProfileForm } from "@/app/profile/profile-form";
import { Card, SectionHead } from "@/components/ui";
import { useShell } from "@/components/shell/shell-context";

/** The page origin does not change without a navigation, so there is
 *  genuinely nothing to subscribe to. */
const subscribeNever = () => () => {};
const readOrigin = () => window.location.origin;
const readNothing = () => "";

function Row({
  title,
  blurb,
  children,
}: {
  title: string;
  /** Only when it says something the title doesn't. */
  blurb?: string;
  children: React.ReactNode;
}) {
  return (
    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: 20,
        padding: "18px 0",
        borderTop: "1px solid var(--rim)",
      }}
    >
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ fontSize: 14, fontWeight: 600 }}>{title}</div>
        {blurb && (
          <p style={{ margin: "4px 0 0", fontSize: 13, lineHeight: 1.5, color: "var(--dim)" }}>
            {blurb}
          </p>
        )}
      </div>
      <div style={{ flex: "none" }}>{children}</div>
    </div>
  );
}

function Toggle({
  on,
  onClick,
  locked,
  label,
}: {
  on: boolean;
  onClick?: () => void;
  locked?: boolean;
  label: string;
}) {
  return (
    <button
      onClick={locked ? undefined : onClick}
      disabled={locked}
      role="switch"
      aria-checked={on}
      aria-label={label}
      title={locked ? "Enforced in code — not switchable" : undefined}
      style={{
        width: 42,
        height: 24,
        borderRadius: 999,
        border: `1px solid ${on ? "var(--orange-bd)" : "var(--rim2)"}`,
        background: on ? "var(--orange-bg)" : "transparent",
        cursor: locked ? "default" : "pointer",
        padding: "0 2px",
        display: "flex",
        alignItems: "center",
        justifyContent: on ? "flex-end" : "flex-start",
        transition: "background var(--t)",
        opacity: locked ? 0.75 : 1,
      }}
    >
      <span
        style={{
          width: 18,
          height: 18,
          borderRadius: "50%",
          background: on ? "var(--orange)" : "var(--quiet)",
          display: "block",
        }}
      />
    </button>
  );
}

export function SettingsView({
  profile,
  account,
  dailyCapUsd,
  children,
}: {
  profile: Profile | null;
  /** Null when the API could not be reached -- not the same as having no
   *  account, so the card says so rather than showing blanks. */
  account: AccountRecord | null;
  dailyCapUsd: number;
  /** More cards, between the intake link and the account. */
  children?: React.ReactNode;
}) {
  const { ambient, toggleAmbient, theme, toggleTheme } = useShell();
  const [copied, setCopied] = useState(false);

  // Built on the client so it carries whatever origin the app is
  // actually being served from -- a hard-coded localhost would be wrong
  // the moment this is deployed, and wrong in exactly the way nobody
  // notices until a client clicks it. The server has no origin to offer,
  // so it says so with an empty snapshot rather than rendering a link
  // that is wrong for one frame.
  //
  // The workspace id comes from the account the page already fetched.
  const origin = useSyncExternalStore(subscribeNever, readOrigin, readNothing);
  const intakeUrl = origin && account?.id ? `${origin}/intake/${account.id}` : null;

  return (
    <>
      <Card pad={26} style={{ maxWidth: 760 }}>
        <SectionHead title="Profile" />
        <div style={{ height: 18 }} />
        <ProfileForm initial={profile} submitLabel="Save changes" />
      </Card>

      <Card pad={26} style={{ maxWidth: 760 }}>
        <SectionHead title="Operation" />
        <div style={{ marginTop: 18, display: "flex", flexDirection: "column" }}>
          <Row
            title="Approve before sending"
            blurb="Always on — nothing is sent without you."
          >
            <Toggle on locked label="Approve before sending (enforced in code)" />
          </Row>

          <Row
            title="Daily spend cap"
            blurb="Past this, it switches to a cheaper model."
          >
            <span className="cw-mono" style={{ fontSize: 14, fontWeight: 500 }}>
              ${dailyCapUsd.toFixed(2)}
            </span>
          </Row>

          <Row
            title="Wake schedule"
          >
            <span className="cw-mono" style={{ fontSize: 14, fontWeight: 500 }}>
              every 5 min
            </span>
          </Row>

          <Row
            title="Ambient lighting"
          >
            <Toggle on={ambient} onClick={toggleAmbient} label="Ambient lighting" />
          </Row>

          <Row title="Light theme">
            <Toggle on={theme === "light"} onClick={toggleTheme} label="Light theme" />
          </Row>
        </div>
      </Card>

      <Card pad={26} style={{ maxWidth: 760 }}>
        <SectionHead title="Your intake link" />
        <p
          style={{
            margin: "8px 0 0",
            fontSize: 13.5,
            lineHeight: 1.6,
            color: "var(--dim)",
            maxWidth: "62ch",
          }}
        >
          Share it with clients. Every enquiry gets a drafted reply for you to approve.
        </p>
        <div className="cw-row" style={{ marginTop: 16, gap: 10 }}>
          <code
            className="cw-mono cw-scroll-x"
            style={{
              flex: "1 1 340px",
              minWidth: 0,
              border: "1px solid var(--rim)",
              borderRadius: "var(--r-ctl)",
              padding: "10px 13px",
              fontSize: 12,
              whiteSpace: "nowrap",
              color: "var(--sub)",
            }}
          >
            {intakeUrl ?? "—"}
          </code>
          <button
            className="cw-btn"
            disabled={!intakeUrl}
            onClick={() => {
              if (!intakeUrl) return;
              navigator.clipboard?.writeText(intakeUrl).then(
                () => setCopied(true),
                // Clipboard access is refused in some contexts; the URL
                // is on screen and selectable either way.
                () => setCopied(false),
              );
            }}
          >
            {copied ? "Copied" : "Copy"}
          </button>
          {intakeUrl && (
            <a className="cw-btn" href={intakeUrl} target="_blank" rel="noopener noreferrer">
              Open
            </a>
          )}
        </div>
        {!profile?.name && (
          <p style={{ margin: "12px 0 0", fontSize: 12.5, color: "var(--warn)" }}>
            Needs a name on your profile first.
          </p>
        )}
      </Card>

      {children}

      <AccountCard account={account} />
    </>
  );
}

/**
 * Who this workspace belongs to, and the two ways out of it. Logging out
 * keeps everything for the next sign-in; deleting removes the workspace and
 * the sign-in with it, and nobody can undo it.
 */
function AccountCard({ account }: { account: AccountRecord | null }) {
  const [confirming, setConfirming] = useState(false);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const demo = account?.anonymous ?? false;

  async function logOut() {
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
    <Card pad={26} style={{ maxWidth: 760 }}>
      <SectionHead title="Your account" />

      {!account ? (
        <p style={{ margin: "8px 0 0", fontSize: 13.5, color: "var(--warn)" }}>
          Couldn&rsquo;t read your account — the agent API didn&rsquo;t answer.
        </p>
      ) : demo ? (
        <KeepWorkspace />
      ) : (
        <p style={{ margin: "8px 0 0", fontSize: 13.5, lineHeight: 1.6, color: "var(--dim)" }}>
          Signed in as <strong style={{ color: "var(--ink)" }}>{account.email}</strong>. Sign in
          again any time with a link sent to that address.
        </p>
      )}

      <div style={{ marginTop: 20, display: "flex", flexDirection: "column" }}>
        <Row
          title="Log out"
          blurb={
            demo
              ? "The demo has no email to sign back in with, so its workspace is left behind."
              : "Sign back in anytime with your email."
          }
        >
          <button className="cw-btn" onClick={logOut}>
            Log out
          </button>
        </Row>

        <Row
          title="Delete this account"
          blurb="Permanently removes your profile and everything in it."
        >
          {confirming ? null : (
            <button
              className="cw-btn"
              style={{ borderColor: "var(--bad)", color: "var(--bad)" }}
              onClick={() => setConfirming(true)}
            >
              Delete
            </button>
          )}
        </Row>

        {confirming && (
          <div
            className="cw-card-sm"
            style={{ padding: 16, borderColor: "var(--bad)", marginBottom: 4 }}
          >
            <p style={{ margin: 0, fontSize: 13, lineHeight: 1.6, color: "var(--sub)" }}>
              This cannot be undone. Type <strong>delete</strong> to confirm.
            </p>
            <div className="cw-row" style={{ marginTop: 12, gap: 10 }}>
              <input
                className="cw-input"
                style={{ flex: "0 1 180px" }}
                value={typed}
                autoFocus
                aria-label="Type delete to confirm"
                onChange={(event) => setTyped(event.target.value)}
              />
              <button
                className="cw-btn"
                style={{ borderColor: "var(--bad)", color: "var(--bad)" }}
                disabled={typed.trim().toLowerCase() !== "delete" || busy}
                onClick={remove}
              >
                {busy ? "Deleting…" : "Delete everything"}
              </button>
              <button
                className="cw-btn"
                disabled={busy}
                onClick={() => {
                  setConfirming(false);
                  setTyped("");
                  setError(null);
                }}
              >
                Cancel
              </button>
            </div>
            {error && (
              <p style={{ margin: "10px 0 0", fontSize: 12.5, color: "var(--bad)" }}>{error}</p>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}


/** The demo is an anonymous sign-in. Adding an email keeps its workspace:
 *  Supabase sends a link, and once it is clicked this is an ordinary
 *  account with the same id. */
function KeepWorkspace() {
  const [state, action, pending] = useActionState(keepWorkspace, null);
  if (state?.sent) {
    return (
      <p style={{ margin: "8px 0 0", fontSize: 13.5, lineHeight: 1.6, color: "var(--dim)" }}>
        Sent a link to <strong style={{ color: "var(--ink)" }}>{state.sent}</strong>. Open it to
        keep this workspace.
      </p>
    );
  }
  return (
    <form action={action} style={{ marginTop: 8 }}>
      <p style={{ margin: 0, fontSize: 13.5, lineHeight: 1.6, color: "var(--dim)" }}>
        You&rsquo;re in the demo. Add your email to keep this workspace and sign back in later.
      </p>
      <div className="cw-row" style={{ marginTop: 12, gap: 10 }}>
        <input
          className="cw-input"
          style={{ flex: "0 1 260px" }}
          name="email"
          type="email"
          autoComplete="email"
          required
          placeholder="you@studio.com"
          aria-label="Email"
        />
        <button type="submit" className="cw-btn cw-btn-primary" disabled={pending}>
          {pending ? "Sending…" : "Keep this workspace"}
        </button>
      </div>
      {state?.error && (
        <p style={{ margin: "10px 0 0", fontSize: 12.5, color: "var(--bad)" }}>{state.error}</p>
      )}
    </form>
  );
}
