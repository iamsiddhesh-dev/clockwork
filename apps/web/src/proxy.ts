import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";
import { COOKIE_OPTIONS, supabaseEnv } from "@/lib/supabase-server";

// Next.js 16 renamed `middleware.ts` to `proxy.ts` (same mechanism,
// `middleware.js` is deprecated -- see node_modules/next/dist/docs).
//
// Two jobs. It keeps the Supabase session fresh: server components cannot
// set cookies, so an expired access token is refreshed here, before any
// page renders, and the new cookies go both onward to the page and back to
// the browser. And it sends a signed-out visitor to /signin. The api checks
// the token on every call regardless; this gate is for the visitor, not for
// security.

// Pages a signed-out visitor may see. /intake is the public lead-capture
// form: the person filling it in is a stranger. /stop is the opt-out link in
// a message a client got.
const OPEN = ["/signin", "/auth/", "/intake/", "/stop/"];

export async function proxy(request: NextRequest) {
  let response = NextResponse.next({ request });
  const { url, key } = supabaseEnv();

  const supabase = createServerClient(url, key, {
    cookieOptions: COOKIE_OPTIONS,
    cookies: {
      getAll: () => request.cookies.getAll(),
      setAll(list, headers) {
        for (const { name, value } of list) request.cookies.set(name, value);
        response = NextResponse.next({ request });
        for (const { name, value, options } of list) response.cookies.set(name, value, options);
        for (const [header, value] of Object.entries(headers ?? {})) {
          response.headers.set(header, value);
        }
      },
    },
  });

  // Checks the token's signature against the project's published keys
  // (fetched once, then cached) and refreshes it when it has expired.
  const { data } = await supabase.auth.getClaims();
  const signedIn = Boolean(data?.claims?.sub);

  const { pathname } = request.nextUrl;
  if (!signedIn && !OPEN.some((prefix) => pathname.startsWith(prefix))) {
    const to = NextResponse.redirect(new URL("/signin", request.url));
    // Keep whatever the refresh attempt cleared, so a dead session is not
    // retried on every request.
    for (const cookie of response.cookies.getAll()) to.cookies.set(cookie);
    return to;
  }

  // The workspace-id cookie from before sign-in existed. Nothing reads it
  // now; browsers that still carry it drop it on their next visit.
  if (request.cookies.has("cw_account")) response.cookies.delete("cw_account");

  return response;
}

export const config = {
  matcher: [
    // Skip static assets and image optimization -- see proxy.ts docs on
    // why an unscoped matcher can silently block CSS/JS/images. Excludes
    // by file extension generally (any public/ asset), not just the
    // couple of Next.js defaults -- caught a real instance of this exact
    // gap while testing: a plain .txt file under public/ was getting
    // redirected instead of served. The link preview and the phone's icon
    // are made by routes with no extension, and read by nobody signed in.
    "/((?!_next/static|_next/image|favicon.ico|opengraph-image|apple-icon|icons/|manifest.webmanifest|.*\.(?:svg|png|jpg|jpeg|gif|webp|ico|txt|pdf|woff2?|css|js|map)$).*)",
  ],
};
