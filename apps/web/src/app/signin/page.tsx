import { redirect } from "next/navigation";
import { maybeToken } from "@/lib/account-server";
import { SignInForm } from "./signin-form";

export const dynamic = "force-dynamic";

export const metadata = { title: "Sign in" };

const ERRORS: Record<string, string> = {
  link: "That sign-in link has expired or was already used. Ask for a new one.",
  workspace: "Signed in, but the workspace couldn’t be opened. Try the link again.",
};

/** The front door: a sign-in link by email, or the demo, which needs no email
 *  and shows a workspace already in use. */
export default async function SignInPage(props: PageProps<"/signin">) {
  if (await maybeToken()) redirect("/");
  const { error } = await props.searchParams;
  return <SignInForm message={typeof error === "string" ? ERRORS[error] : undefined} />;
}
