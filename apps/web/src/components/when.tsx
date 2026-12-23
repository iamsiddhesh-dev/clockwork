"use client";

import { useSyncExternalStore } from "react";
import { whenText } from "@/lib/when";

const never = () => () => {};

/** False while the server's markup is being taken over, then true. */
export function useInBrowser(): boolean {
  return useSyncExternalStore(never, () => true, () => false);
}

/** When something was or will be, in the reader's own time zone. The server
 *  draws it in UTC, the only zone it knows. */
export function When({ iso, now }: { iso: string | null; now: string }) {
  const inBrowser = useInBrowser();
  if (!iso) return null;
  return <time dateTime={iso}>{whenText(iso, now, inBrowser ? undefined : "UTC")}</time>;
}
