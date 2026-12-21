import { redirect } from "next/navigation";
import { maybeToken } from "@/lib/account-server";
import { SignInForm } from "./signin-form";

export const dynamic = "force-dynamic";

export const metadata = { title: "Sign in" };

const ERRORS: Record<string, string> = {
  link: "That sign-in link has expired or was already used. Ask for a new one.",
  workspace: "Signed in, but the workspace couldn't be opened. Try the link again.",
};

/**
 * The front door: a sign-in link by email, or the demo, which needs no
 * email and shows a workspace already in use.
 */
export default async function SignInPage(props: PageProps<"/signin">) {
  if (await maybeToken()) redirect("/");
  const { error } = await props.searchParams;
  const message = typeof error === "string" ? ERRORS[error] : undefined;

  return (
    <div style={{ width: "100%", maxWidth: 440, margin: "0 auto", padding: "48px 0" }}>
      <div className="cw-card" style={{ padding: "clamp(24px, 4vw, 38px)" }}>
        <h1 className="cw-h1">Clockwork</h1>
        <p style={{ margin: "10px 0 0", fontSize: 14, color: "var(--dim)" }}>
          Sign in with a link sent to your email. No password.
        </p>
        {message && (
          <p style={{ margin: "14px 0 0", fontSize: 13.5, color: "var(--bad)" }}>{message}</p>
        )}

        <SignInForm />
      </div>
    </div>
  );
}
