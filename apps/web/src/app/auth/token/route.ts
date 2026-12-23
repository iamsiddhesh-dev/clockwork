import { serverSupabase, supabaseEnv } from "@/lib/supabase-server";

/**
 * The access token, for client components that call the API, and what they
 * need to open the live connection (lib/live.ts): the project's address and
 * its publishable key, neither of them a secret, and whose channel to join.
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
  const { url, key } = supabaseEnv();
  return Response.json(
    {
      access_token: session.access_token,
      expires_at: session.expires_at,
      user_id: session.user.id,
      supabase_url: url,
      supabase_key: key,
    },
    { headers },
  );
}
