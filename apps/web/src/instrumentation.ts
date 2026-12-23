import type { Instrumentation } from "next";

/** Errors thrown while the server renders a page or answers a route. */
export const onRequestError: Instrumentation.onRequestError = async (error, _request, context) => {
  // The request is not passed on: its path and headers name people.
  if (process.env.NEXT_RUNTIME !== "nodejs" || !process.env.NEXT_PUBLIC_SENTRY_DSN) return;
  const { reportOnServer } = await import("./lib/sentry-server");
  await reportOnServer(error, context.routePath);
};
