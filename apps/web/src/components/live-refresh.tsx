"use client";

import { useRouter } from "next/navigation";
import { useLive, type LiveTable } from "@/lib/live";
import { useShell, useSummaryChange } from "./shell/shell-context";

/** Re-renders a server page's data when one of `tables` changes. */
export function LiveRefresh({ tables }: { tables: LiveTable[] }) {
  const router = useRouter();
  useLive(() => router.refresh(), { tables, connects: true });
  return null;
}

/** The same for a page about letters, which also hears of a change from the
 *  frame's summary. `everyMs` asks for that more often than the frame does
 *  while there is no live connection. */
export function LettersRefresh({ everyMs }: { everyMs?: number }) {
  const router = useRouter();
  const { refreshSummary } = useShell();
  useSummaryChange(() => router.refresh());
  useLive(refreshSummary, { tables: [], everyMs });
  return <LiveRefresh tables={["approval"]} />;
}
