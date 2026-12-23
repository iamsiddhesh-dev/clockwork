import { captureException, flush, init, linkedErrorsIntegration } from "@sentry/node";
import { sentryOptions } from "./sentry-options";

init({ ...sentryOptions, integrations: [linkedErrorsIntegration()] });

/** `route` is the file that was rendering, with no ids in it. Waits for the
 *  event to leave: a serverless instance is frozen once it has answered. */
export async function reportOnServer(error: unknown, route: string): Promise<void> {
  captureException(error, { tags: { route } });
  await flush(2000);
}
