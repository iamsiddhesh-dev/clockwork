"use client";

import { useSyncExternalStore } from "react";
import { whenText } from "@/lib/when";

const never = () => () => {};

/** False while the server's markup is being taken over, then true. */
export function useInBrowser(): boolean {
  return useSyncExternalStore(never, () => true, () => false);
}

/** When something was or will be, in the reader's own time zone. The server
 *  draws it in UTC, the only zone it knows. `inline` is for the middle of a
 *  sentence: "yesterday", where a list says "Yesterday". */
export function When({ iso, now, inline }: { iso: string | null; now: string; inline?: boolean }) {
  const inBrowser = useInBrowser();
  if (!iso) return null;
  const text = whenText(iso, now, inBrowser ? undefined : "UTC");
  return <time dateTime={iso}>{inline ? text.replace(/^(Yesterday|Tomorrow)$/, (day) => day.toLowerCase()) : text}</time>;
}
