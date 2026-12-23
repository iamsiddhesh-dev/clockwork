/**
 * What an error may carry to Sentry: where the code broke, and not what it was
 * holding. The same rule as the api's reporting.py. An event is rebuilt from
 * what is listed here, so no request, breadcrumb, user or url goes with it.
 */
import type { ErrorEvent } from "@sentry/core";

/** Errors whose message is the engine describing the code. Any other message
 *  may quote what was on screen: an api refusal, a piece of unreadable JSON. */
const ABOUT_THE_CODE = new Set(["TypeError", "ReferenceError", "RangeError"]);

/** A frame names a file of ours. A script written into a page is named by the
 *  page's address, and an opt-out page's address holds its secret. */
function builtFile(filename: string | undefined): string | undefined {
  const name = filename?.split(/[?#]/)[0];
  return name && /[/\\](_next|\.next|node_modules)[/\\]/.test(name) ? name : undefined;
}

export function scrub(event: ErrorEvent): ErrorEvent {
  return {
    type: undefined,
    event_id: event.event_id,
    timestamp: event.timestamp,
    level: event.level,
    platform: event.platform,
    environment: event.environment,
    release: event.release,
    sdk: event.sdk,
    tags: event.tags,
    // Which source map goes with which built file.
    debug_meta: event.debug_meta,
    exception: {
      values: event.exception?.values?.map((value) => ({
        type: value.type,
        value: ABOUT_THE_CODE.has(value.type ?? "") ? value.value : undefined,
        mechanism: value.mechanism && {
          type: value.mechanism.type,
          handled: value.mechanism.handled,
        },
        stacktrace: {
          frames: value.stacktrace?.frames?.map((frame) => ({
            filename: builtFile(frame.filename),
            function: frame.function,
            lineno: frame.lineno,
            colno: frame.colno,
            in_app: frame.in_app,
          })),
        },
      })),
    },
  };
}
