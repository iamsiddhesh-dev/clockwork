"use client";

import { useActionState } from "react";
import { startDemo } from "@/lib/session-actions";

/** Opens the demo: a workspace already in use, no email asked. */
export function TryDemo({ className, plain }: { className?: string; plain?: boolean }) {
  const [state, open, opening] = useActionState(startDemo, null);
  return (
    <form action={open}>
      <button type="submit" className={className} disabled={opening}>
        {!plain && <i />}
        {opening ? "Opening the demo" : "Try the demo"}
      </button>
      {state?.error && !opening && (
        <p className="f-wrong" role="alert">
          {state.error}
        </p>
      )}
    </form>
  );
}
