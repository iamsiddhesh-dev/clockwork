import { scrub } from "./scrub";

/** Shared by the browser and the server. Errors only, and nothing the SDK
 *  would gather by itself: what is reported is what we hand it. */
export const sentryOptions = {
  dsn: process.env.NEXT_PUBLIC_SENTRY_DSN,
  environment: process.env.NEXT_PUBLIC_VERCEL_ENV ?? "local",
  release: process.env.NEXT_PUBLIC_VERCEL_GIT_COMMIT_SHA,
  defaultIntegrations: false as const,
  sendClientReports: false,
  maxBreadcrumbs: 0,
  beforeSend: scrub,
};
