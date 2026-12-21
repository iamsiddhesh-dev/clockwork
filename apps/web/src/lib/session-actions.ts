"use server";

import { headers } from "next/headers";
import { redirect } from "next/navigation";
import { api } from "./api";
import { serverSupabase } from "./supabase-server";

/**
 * Sign-in actions. Server actions are reachable by anyone who can POST to
 * the page, so none of these trusts anything but the session cookie and
 * the form fields it is given.
 */

export type FormState = { error?: string; sent?: string } | null;

/** Where Supabase sends the person back to. Must be in the project's
 *  allowed redirect URLs (Authentication → URL Configuration). */
async function callbackUrl(): Promise<string> {
  const origin = (await headers()).get("origin");
  if (!origin) throw new Error("no origin on a server action");
  return `${origin}/auth/callback`;
}

function cleanEmail(value: FormDataEntryValue | null): string | null {
  const email = String(value ?? "").trim();
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email) ? email : null;
}

/** What to show for a failed send. The real reason goes to the server log,
 *  where whoever runs the app can see it; the page says whose problem it is. */
function readable(error: { message: string; status?: number }): string {
  console.error("supabase auth refused to send an email:", error.status, error.message);
  if (/rate limit|too many/i.test(error.message)) {
    return "Too many sign-in emails just now. Wait a few minutes and try again.";
  }
  if (/invalid|validate/i.test(error.message) && (error.status ?? 500) < 500) {
    return "That address was refused. Check it and try again.";
  }
  return "We couldn't send the email just now. Try again in a few minutes.";
}

export async function sendMagicLink(_: FormState, form: FormData): Promise<FormState> {
  const email = cleanEmail(form.get("email"));
  if (!email) return { error: "That doesn't look like an email address." };
  const supabase = await serverSupabase();
  const { error } = await supabase.auth.signInWithOtp({
    email,
    options: { emailRedirectTo: await callbackUrl(), shouldCreateUser: true },
  });
  if (error) return { error: readable(error) };
  return { sent: email };
}

/** "Try the demo": an anonymous sign-in and a workspace already in use. */
export async function startDemo(): Promise<FormState> {
  const supabase = await serverSupabase();
  const { data, error } = await supabase.auth.signInAnonymously();
  if (error || !data.session) {
    return { error: "The demo couldn't start just now. Try again in a minute." };
  }
  try {
    await api.startDemo(data.session.access_token);
  } catch {
    await supabase.auth.signOut();
    return { error: "The demo couldn't start just now. Try again in a minute." };
  }
  redirect("/overview");
}

export async function signOut(): Promise<void> {
  const supabase = await serverSupabase();
  await supabase.auth.signOut();
  redirect("/signin");
}

/** Turns the anonymous demo sign-in into an email one, keeping the
 *  workspace: Supabase emails a link, and the user id stays the same. */
export async function keepWorkspace(_: FormState, form: FormData): Promise<FormState> {
  const email = cleanEmail(form.get("email"));
  if (!email) return { error: "That doesn't look like an email address." };
  const supabase = await serverSupabase();
  const { error } = await supabase.auth.updateUser(
    { email },
    { emailRedirectTo: await callbackUrl() },
  );
  if (error) return { error: readable(error) };
  return { sent: email };
}
