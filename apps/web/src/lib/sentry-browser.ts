import { captureException, dedupeIntegration, init, linkedErrorsIntegration } from "@sentry/browser";
import { sentryOptions } from "./sentry-options";

init({ ...sentryOptions, integrations: [dedupeIntegration(), linkedErrorsIntegration()] });

export { captureException };
