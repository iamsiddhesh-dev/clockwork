import { NextResponse, type NextRequest } from "next/server";
import { api, ApiError } from "@/lib/api";
import { sessionToken } from "@/lib/supabase-server";

/**
 * Where Google sends the browser back after "Connect Gmail".
 *
 * The code and state go to the API with this person's own access token; the
 * API refuses a state that another workspace started. Settings then says how
 * it went, from a fixed set of outcomes and never from words in the URL.
 */
export async function GET(request: NextRequest) {
  const params = request.nextUrl.searchParams;
  const back = (outcome: string) =>
    NextResponse.redirect(new URL(`/settings?gmail=${outcome}`, request.url));

  const token = await sessionToken();
  if (!token) return NextResponse.redirect(new URL("/signin", request.url));

  const code = params.get("code");
  const state = params.get("state");
  // `error=access_denied`: they pressed Cancel on Google's page.
  if (!code || !state) return back(params.get("error") === "access_denied" ? "cancelled" : "failed");

  try {
    await api.finishMailbox(token, code, state);
  } catch (err) {
    return back(err instanceof ApiError && err.status === 403 ? "permissions" : "failed");
  }
  return back("connected");
}
