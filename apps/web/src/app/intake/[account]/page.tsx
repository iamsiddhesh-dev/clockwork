import { notFound } from "next/navigation";
import { apiBase } from "@/lib/api";
import { IntakeForm } from "./intake-form";

export const dynamic = "force-dynamic";

export const metadata = { title: "Start a project" };

type Freelancer = {
  name: string;
  title: string | null;
  turnstile_site_key?: string;
};

/**
 * The public lead-capture form. No sign-in and no app frame: the person filling
 * this in is a stranger. proxy.ts exempts this path for that reason.
 */
export default async function IntakePage(props: PageProps<"/intake/[account]">) {
  const { account } = await props.params;

  const response = await fetch(`${apiBase()}/intake/${account}`, { cache: "no-store" }).catch(
    () => null,
  );

  // A 404 means the link is wrong or the freelancer never set up. There is
  // nobody to write to, and a form that goes nowhere would be worse.
  if (!response || !response.ok) notFound();

  const freelancer = (await response.json()) as Freelancer;
  return (
    <IntakeForm account={account} freelancer={freelancer} siteKey={freelancer.turnstile_site_key} />
  );
}
