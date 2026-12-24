import { api, type Profile } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { ApiDown } from "@/components/api-down";
import { SettingsView } from "./settings-view";

export const dynamic = "force-dynamic";

export const metadata = { title: "Settings" };

/** Marks "the profile couldn't be fetched", which must never be confused with
 *  "there is no profile yet". */
const UNREACHABLE = Symbol("unreachable");

export default async function SettingsPage(props: PageProps<"/settings">) {
  const token = await requireToken();
  const { gmail } = await props.searchParams;
  const [profile, summary, account, mailbox, people] = await Promise.all([
    api.getProfile(token).catch((): typeof UNREACHABLE => UNREACHABLE),
    api.summary(token).catch(() => null),
    api.getAccount(token).catch(() => null),
    api.getMailbox(token).catch(() => null),
    api.listSuppressions(token).catch(() => null),
  ]);

  // A failed read caught into null would draw an empty form over a real
  // profile. The form only appears over data that was actually read.
  if (profile === UNREACHABLE) return <ApiDown what="Your settings" />;

  return (
    <SettingsView
      profile={profile as Profile | null}
      account={account}
      mailbox={mailbox}
      people={people}
      dailyCapUsd={summary?.daily_cap_usd ?? 5}
      outcome={typeof gmail === "string" ? gmail : undefined}
    />
  );
}
