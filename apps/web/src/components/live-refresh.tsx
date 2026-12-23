"use client";

import { useRouter } from "next/navigation";
import { useLive, type LiveTable } from "@/lib/live";

/** Re-renders a server page's data when one of `tables` changes. */
export function LiveRefresh({ tables }: { tables: LiveTable[] }) {
  const router = useRouter();
  useLive(() => router.refresh(), { tables, connects: true });
  return null;
}
