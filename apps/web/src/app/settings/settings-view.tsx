"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import { useLook } from "@/components/shell/shell-context";
import type { Look } from "@/components/shell/look";
import { Title } from "@/components/title";
import type { AccountRecord, MailboxState, Profile, Suppression } from "@/lib/api";
import { AccountSection } from "./account-section";
import { EmailSection } from "./email-section";
import { ProfileSections } from "./profile-sections";
import { Entry, Section } from "./section";
import { StopsSection } from "./stops-section";

/** The page origin does not change without a navigation, so there is nothing
 *  to subscribe to. */
const subscribeNever = () => () => {};
const readOrigin = () => window.location.origin;
const readNothing = () => "";

export function SettingsView({
  profile,
  account,
  mailbox,
  people,
  dailyCapUsd,
  outcome,
}: {
  profile: Profile | null;
  /** These three are null when the API could not be reached, which is not the
   *  same as having nothing, so each says so. */
  account: AccountRecord | null;
  mailbox: MailboxState | null;
  people: Suppression[] | null;
  dailyCapUsd: number;
  outcome?: string;
}) {
  // A link to one part arrives while the skeleton is still up, which has no
  // such part to scroll to.
  useEffect(() => {
    document.getElementById(window.location.hash.slice(1))?.scrollIntoView();
  }, []);

  return (
    <>
      <header className="head">
        <div>
          <Title>Settings</Title>
          <p className="say">Changes save by themselves.</p>
        </div>
      </header>

      <ProfileSections initial={profile} />
      <IntakeSection account={account} named={Boolean(profile?.name)} />
      <EmailSection state={mailbox} demo={account?.anonymous ?? false} outcome={outcome} />
      <StopsSection people={people} />

      <Section id="agent" title="The agent" about="It never sends without your yes. That can’t be turned off.">
        <Entry mark="done" note="Always">
          Asks before sending
        </Entry>
        <Entry mark="done" note="Every 5 minutes">
          Looks for replies
        </Entry>
        <Entry mark="done" note={`$${dailyCapUsd.toFixed(2)} a day, then cheaper models`}>
          Spends at most
        </Entry>
      </Section>

      <LookSection />
      <AccountSection account={account} />
    </>
  );
}

function IntakeSection({ account, named }: { account: AccountRecord | null; named: boolean }) {
  // Built in the browser so it carries whatever origin the app is served from:
  // a hard-coded one would be wrong the moment this is deployed.
  const origin = useSyncExternalStore(subscribeNever, readOrigin, readNothing);
  const url = origin && account?.id ? `${origin}/intake/${account.id}` : "";
  const [copied, setCopied] = useState(false);

  return (
    <Section
      id="intake"
      title="Intake link"
      about={
        <>
          Send it to anyone who asks to work with you. Their answers become a new client here.{" "}
          {url && (
            <a href={url} target="_blank" rel="noopener noreferrer">
              See the form
            </a>
          )}
        </>
      }
    >
      <div className="copy-row">
        <input className="input" readOnly value={url} aria-label="Your intake link" onFocus={(e) => e.target.select()} />
        <button
          type="button"
          className="btn"
          disabled={!url}
          onClick={() =>
            navigator.clipboard?.writeText(url).then(
              () => {
                setCopied(true);
                window.setTimeout(() => setCopied(false), 1800);
              },
              // Refused in some places; the link is on screen and selectable.
              () => {},
            )
          }
        >
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      {!named && <p className="set-say bad">The form needs your name before it works.</p>}
    </Section>
  );
}

const LOOKS: { key: Look; label: string }[] = [
  { key: "light", label: "Light" },
  { key: "dark", label: "Dark" },
];

function LookSection() {
  const [look, setLook] = useLook();

  function change(next: Look) {
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (document.startViewTransition && !still) document.startViewTransition(() => setLook(next));
    else setLook(next);
  }

  return (
    <Section id="look" title="Look">
      <div className="seg" role="group" aria-label="Look">
        <i aria-hidden="true" />
        {LOOKS.map(({ key, label }) => (
          <button key={key} type="button" aria-pressed={look === key} onClick={() => change(key)}>
            {label}
          </button>
        ))}
      </div>
    </Section>
  );
}
