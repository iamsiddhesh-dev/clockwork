import { createServerClient, type CookieOptionsWithName } from "@supabase/ssr";
import { cookies } from "next/headers";

/**
 * Supabase Auth, server side only.
 *
 * Every sign-in call (magic link, anonymous demo, sign-out, token refresh)
 * runs here, in server actions, route handlers and proxy.ts. The session
 * cookies are httpOnly, so no script in the page can read the refresh
 * token; the browser only ever holds a short-lived access token, from
 * /auth/token. See docs/adr/0006-supabase-sign-in.md.
 *
 * Read at run time, never inlined into the browser bundle, so neither
 * variable needs the NEXT_PUBLIC_ prefix.
 */
export function supabaseEnv(): { url: string; key: string } {
  const url = process.env.SUPABASE_URL?.trim();
  const key = process.env.SUPABASE_ANON_KEY?.trim();
  if (!url || !key) throw new Error("SUPABASE_URL and SUPABASE_ANON_KEY must be set");
  return { url, key };
}

export const COOKIE_OPTIONS: CookieOptionsWithName = {
  httpOnly: true,
  sameSite: "lax",
  path: "/",
  // Browsers accept Secure cookies on http://localhost, so this holds for
  // the local stack too.
  secure: process.env.NODE_ENV === "production",
};

/** A client for one server render, server action or route handler. Setting
 *  cookies fails quietly during a render, where Next forbids it; proxy.ts
 *  has already refreshed the session by then. */
export async function serverSupabase() {
  const store = await cookies();
  const { url, key } = supabaseEnv();
  return createServerClient(url, key, {
    cookieOptions: COOKIE_OPTIONS,
    cookies: {
      getAll: () => store.getAll(),
      setAll(list) {
        try {
          for (const { name, value, options } of list) store.set(name, value, options);
        } catch {
          // A server component render: cookies are read-only there.
        }
      },
    },
  });
}

/** The current access token, or null when signed out. */
export async function sessionToken(): Promise<string | null> {
  const supabase = await serverSupabase();
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token ?? null;
}
