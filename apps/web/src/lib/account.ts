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
/** Counts the times the token was forgotten: one asked for before that must
 *  not be kept when it arrives after. */
let forgotten = 0;

/** Thrown when there is no session: the caller should go to /signin. */
export class SignedOut extends Error {
  constructor() {
    super("Signed out");
    this.name = "SignedOut";
  }
}

async function fetchToken(): Promise<string> {
  const asked = forgotten;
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
  if (asked !== forgotten) throw new SignedOut();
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
  if (!pending) {
    const asking = fetchToken().finally(() => {
      if (pending === asking) pending = null;
    });
    pending = asking;
  }
  return pending;
}

export async function liveChannel(): Promise<LiveChannel> {
  await accessToken();
  if (!cached) throw new SignedOut();
  return cached.channel;
}

function drop() {
  forgotten += 1;
  pending = null;
  cached = null;
}

// Every tab shares the one session, so when it changes hands in one, the
// others must not go on calling as the last person.
const tabs = typeof window === "undefined" ? null : new BroadcastChannel("cw-session");
if (tabs) tabs.onmessage = drop;

/** Forget the token held in memory, and any being fetched, here and in the
 *  other tabs: after signing out or a 401. */
export function forgetToken() {
  drop();
  tabs?.postMessage("forget");
}
