"use client";

import { Broken } from "@/components/broken";
import { Mark } from "@/components/shell/logo";
import "./globals.css";

/** For an error in the root layout itself, which this stands in for. */
export default function GlobalError(props: { error: unknown; retry: () => void }) {
  return (
    <html lang="en" data-theme="light">
      <body style={{ padding: "32px clamp(20px, 5vw, 72px)" }}>
        <span className="logo">
          <Mark />
          Clockwork
        </span>
        <Broken {...props} />
      </body>
    </html>
  );
}
