import { redirect } from "next/navigation";
import { sessionToken } from "./supabase-server";

/**
 * Sign-in, server side: the access token every API call needs.
 *
 * proxy.ts has already refreshed the session and bounced signed-out
 * visitors, but this checks again anyway: a matcher change should never
 * silently un-gate a page.
 */
export async function requireToken(): Promise<string> {
  const token = await sessionToken();
  if (!token) redirect("/signin");
  return token;
}

/** The access token if signed in, without redirecting. */
export async function maybeToken(): Promise<string | null> {
  return sessionToken();
}
