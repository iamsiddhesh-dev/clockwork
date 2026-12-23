import { api, type Profile } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { ApiDown, PageHead } from "@/components/ui";
import { GmailCard, OptOutCard } from "./gmail-card";
import { SettingsView } from "./settings-view";

export const dynamic = "force-dynamic";

export const metadata = { title: "Settings" };

/** Marks "the profile couldn't be fetched", which must never be confused
 *  with "there is no profile yet" -- see below. */
const UNREACHABLE = Symbol("unreachable");

export default async function SettingsPage(props: PageProps<"/settings">) {
  const token = await requireToken();
  const { gmail } = await props.searchParams;
  const [profile, summary, record, mailbox, optedOut] = await Promise.all([
    api.getProfile(token).catch((): typeof UNREACHABLE => UNREACHABLE),
    api.summary(token).catch(() => null),
    api.getAccount(token).catch(() => null),
    api.getMailbox(token).catch(() => null),
    api.listSuppressions(token).catch(() => null),
  ]);

  // A failed fetch used to be caught into null, which the form reads as
  // "no profile" -- so a hiccup rendered an empty profile form over a real
  // one, one Save away from overwriting it with blanks. Show the retrying
  // screen instead; the form only appears over data it actually read.
  if (profile === UNREACHABLE) return <ApiDown what="Your settings" />;

  return (
    <>
      <PageHead kicker="What the agent knows, and what it may do." title="Settings" />
      <SettingsView
        profile={profile as Profile | null}
        account={record}
        dailyCapUsd={summary?.daily_cap_usd ?? 5}
      >
        <GmailCard
          state={mailbox}
          demo={record?.anonymous ?? false}
          outcome={typeof gmail === "string" ? gmail : undefined}
        />
        {optedOut && <OptOutCard people={optedOut} />}
      </SettingsView>
    </>
  );
}
