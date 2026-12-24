"use client";

import { useState } from "react";
import { Door } from "@/components/door/door";
import { API_URL } from "@/lib/api";

/** One question, one button, in ink: orange would push people to press it. */
export function StopButton({
  path,
  name,
  email,
  stopped,
}: {
  path: string;
  name: string;
  email: string;
  stopped: boolean;
}) {
  const [state, setState] = useState<"ask" | "busy" | "done" | "error">(stopped ? "done" : "ask");

  async function stop() {
    setState("busy");
    try {
      const response = await fetch(`${API_URL}${path}`, { method: "POST" });
      setState(response.ok ? "done" : "error");
    } catch {
      setState("error");
    }
  }

  return (
    <Door>
      {state === "done" ? (
        <>
          <h1 className="title">You won&rsquo;t get more email</h1>
          <p role="status">
            {name} can no longer write to <strong>{email}</strong> from here.
          </p>
        </>
      ) : (
        <>
          <h1 className="title">Stop email from {name}?</h1>
          <p>
            They won&rsquo;t be able to write to <strong>{email}</strong> from here any more,
            including about work in progress.
          </p>
          <div className="door-actions">
            <button type="button" className="btn ink" disabled={state === "busy"} onClick={stop}>
              Stop emails
            </button>
          </div>
          {state === "error" && (
            <p className="set-say bad" role="alert">
              That didn&rsquo;t work. Try again in a moment.
            </p>
          )}
        </>
      )}
      <div className="door-ends">
        <span>Made with Clockwork</span>
      </div>
    </Door>
  );
}
