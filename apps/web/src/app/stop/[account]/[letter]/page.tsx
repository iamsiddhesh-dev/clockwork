import { notFound } from "next/navigation";
import { apiBase } from "@/lib/api";
import { StopButton } from "./stop-button";

export const dynamic = "force-dynamic";

export const metadata = { title: "Stop emails", robots: { index: false } };

/**
 * Where the opt-out link in every message leads. No sign-in: whoever got the
 * message is a client. Opening the page changes nothing, because mail
 * scanners open links too; the button does.
 */
export default async function StopPage(props: PageProps<"/stop/[account]/[letter]">) {
  const { account, letter } = await props.params;
  const path = `/stop/${encodeURIComponent(account)}/${encodeURIComponent(letter)}`;
  const response = await fetch(`${apiBase()}${path}`, { cache: "no-store" });
  if (response.status === 404) notFound();
  if (!response.ok) throw new Error(`opt-out page: the API answered ${response.status}`);

  const { name, email, stopped } = (await response.json()) as {
    name: string | null;
    email: string;
    stopped: boolean;
  };
  return <StopButton path={path} name={name ?? "this sender"} email={email} stopped={stopped} />;
}
