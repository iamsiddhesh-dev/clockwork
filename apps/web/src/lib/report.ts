/**
 * Report an error in the browser. The SDK is fetched when there is first
 * something to report, so a page that works downloads none of it. Off without
 * NEXT_PUBLIC_SENTRY_DSN.
 */
export function report(error: unknown): void {
  if (!process.env.NEXT_PUBLIC_SENTRY_DSN) return;
  import("./sentry-browser")
    .then(({ captureException }) => captureException(error))
    // Reporting a failure must not become one.
    .catch(() => {});
}
