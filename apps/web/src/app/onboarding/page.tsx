import { redirect } from "next/navigation";
import { api } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { OnboardingFlow } from "./onboarding-flow";

export const dynamic = "force-dynamic";

export const metadata = { title: "Set up" };

/** Setting up a new workspace, straight after the first sign-in. */
export default async function OnboardingPage() {
  const token = await requireToken();

  // Pre-filled for someone who started and came back.
  const [profile, account] = await Promise.all([
    api.getProfile(token).catch(() => null),
    api.getAccount(token).catch(() => null),
  ]);

  // Someone already set up must not be asked again: finishing this a second
  // time re-runs the whole setup over a workspace that has leads in it.
  if (profile?.name) redirect("/today");

  return <OnboardingFlow initial={profile} email={account?.email ?? null} />;
}
