"use client";

import { Broken } from "@/components/broken";
import "./globals.css";

/** For an error in the root layout itself, which this stands in for. */
export default function GlobalError(props: { error: unknown; retry: () => void }) {
  return (
    <html lang="en" data-theme="dark">
      <body style={{ padding: 24 }}>
        <Broken {...props} />
      </body>
    </html>
  );
}
