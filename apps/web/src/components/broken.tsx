"use client";

import { useEffect } from "react";
import { report } from "@/lib/report";
import { Empty } from "./ui";

/** What an error boundary shows. `retry` renders the page again. */
export function Broken({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    // One with a digest was thrown on the server, which has reported it
    // (instrumentation.ts) and sent the browser only a stand-in.
    if (!(error as { digest?: string } | null)?.digest) report(error);
  }, [error]);

  return (
    <Empty title="Something broke">
      This page hit an error.
      <br />
      <button type="button" className="cw-btn cw-btn-primary" style={{ marginTop: 18 }} onClick={retry}>
        Try again
      </button>
    </Empty>
  );
}
