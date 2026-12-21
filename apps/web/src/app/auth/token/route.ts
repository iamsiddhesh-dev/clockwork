import { serverSupabase } from "@/lib/supabase-server";

/**
 * The access token, for client components that call the API.
 *
 * Same origin only (no CORS headers), and never cached: the response is
 * one person's credential. Refreshing an expired token here writes the new
 * session cookies on this response.
 */
export async function GET() {
  const supabase = await serverSupabase();
  const { data } = await supabase.auth.getSession();
  const session = data.session;
  const headers = { "Cache-Control": "private, no-store" };
  if (!session) return Response.json({ error: "signed out" }, { status: 401, headers });
  return Response.json(
    { access_token: session.access_token, expires_at: session.expires_at },
    { headers },
  );
}
