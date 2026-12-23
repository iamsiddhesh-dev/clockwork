/**
 * Sign-in, client side.
 *
 * The session lives in httpOnly cookies that no script here can read (see
 * lib/supabase-server.ts). Client components that call the API ask the
 * web server for the current access token instead, and keep it in memory
 * until shortly before it expires. A token lasts an hour, so a page asks
 * once, and again only if it stays open that long.
 */

/** Where the live connection goes, and whose channel it joins. */
export type LiveChannel = { url: string; key: string; userId: string };

type Cached = { token: string; expiresAt: number; channel: LiveChannel };

/** Ask again this long before the token expires, so a call never leaves
 *  with a token that dies on the way. */
const MARGIN_MS = 60_000;

let cached: Cached | null = null;
let pending: Promise<string> | null = null;

/** Thrown when there is no session: the caller should go to /signin. */
export class SignedOut extends Error {
  constructor() {
    super("Signed out");
    this.name = "SignedOut";
  }
}

async function fetchToken(): Promise<string> {
  const res = await fetch("/auth/token", { cache: "no-store" });
  if (res.status === 401) throw new SignedOut();
  if (!res.ok) throw new Error(`Couldn't check your sign-in (${res.status})`);
  const body = (await res.json()) as {
    access_token: string;
    expires_at: number;
    user_id: string;
    supabase_url: string;
    supabase_key: string;
  };
  cached = {
    token: body.access_token,
    expiresAt: body.expires_at * 1000,
    channel: { url: body.supabase_url, key: body.supabase_key, userId: body.user_id },
  };
  return body.access_token;
}

/** The current access token. Concurrent callers share one request. */
export async function accessToken(): Promise<string> {
  if (cached && cached.expiresAt - MARGIN_MS > Date.now()) return cached.token;
  pending ??= fetchToken().finally(() => {
    pending = null;
  });
  return pending;
}

export async function liveChannel(): Promise<LiveChannel> {
  await accessToken();
  if (!cached) throw new SignedOut();
  return cached.channel;
}

/** Forget the token held in memory, after signing out or a 401. */
export function forgetToken() {
  cached = null;
}
