import type { EmailOtpType } from "@supabase/supabase-js";
import { NextResponse, type NextRequest } from "next/server";
import { api } from "@/lib/api";
import { serverSupabase } from "@/lib/supabase-server";

/**
 * Where the magic link lands.
 *
 * Supabase's default email sends `?code=`, which is exchanged with the
 * verifier this browser kept when it asked for the link, so it only works
 * in the browser that asked. A template that sends `?token_hash=&type=`
 * works in any browser; both are accepted.
 *
 * Then the workspace is made (the API's POST /accounts does nothing if it
 * is already there), and "/" sends a new user to onboarding.
 */
export async function GET(request: NextRequest) {
  const params = request.nextUrl.searchParams;
  const failed = (reason: string) =>
    NextResponse.redirect(new URL(`/signin?error=${reason}`, request.url));

  const supabase = await serverSupabase();
  const code = params.get("code");
  const tokenHash = params.get("token_hash");
  const type = params.get("type") as EmailOtpType | null;

  const { data, error } = code
    ? await supabase.auth.exchangeCodeForSession(code)
    : tokenHash && type
      ? await supabase.auth.verifyOtp({ token_hash: tokenHash, type })
      : { data: { session: null }, error: new Error("no code") };
  if (error || !data.session) return failed("link");

  try {
    await api.createAccount(data.session.access_token);
  } catch {
    return failed("workspace");
  }
  return NextResponse.redirect(new URL("/", request.url));
}
