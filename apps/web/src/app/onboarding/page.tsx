import { redirect } from "next/navigation";
import { api } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { OnboardingFlow } from "./onboarding-flow";

export const dynamic = "force-dynamic";

export const metadata = { title: "Set up" };

/**
 * Setting up a new workspace, straight after the first sign-in.
 */
export default async function OnboardingPage() {
  const token = await requireToken();

  // Pre-fill if they started and came back: onboarding shouldn't punish
  // someone for closing the tab halfway through.
  const profile = await api.getProfile(token).catch(() => null);

  // Someone who has already set up is not a new user and must not be
  // asked to set up again -- finishing this flow a second time re-runs
  // the whole kickoff against a workspace that already has leads in it.
  // Editing an existing profile lives in Settings, which is where the
  // rest of the workspace's knobs are.
  if (profile?.name) redirect("/overview");

  return <OnboardingFlow initial={profile} />;
}
