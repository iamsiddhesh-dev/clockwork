"use client";

import { useState } from "react";
import { API_URL } from "@/lib/api";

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
  const note = { margin: "12px 0 0", fontSize: 14, lineHeight: 1.6, color: "var(--dim)" };

  async function stop() {
    setState("busy");
    try {
      const response = await fetch(`${API_URL}${path}`, { method: "POST" });
      setState(response.ok ? "done" : "error");
    } catch {
      setState("error");
    }
  }

  if (state === "done") {
    return (
      <>
        <h1 className="cw-h1">You won&rsquo;t get more email</h1>
        <p style={note}>
          {name} can no longer write to <strong style={{ color: "var(--ink)" }}>{email}</strong>{" "}
          from here.
        </p>
      </>
    );
  }
  return (
    <>
      <h1 className="cw-h1">Stop email from {name}?</h1>
      <p style={note}>
        They won&rsquo;t be able to write to <strong style={{ color: "var(--ink)" }}>{email}</strong>{" "}
        from here any more, including about work in progress.
      </p>
      <button
        className="cw-btn cw-btn-primary"
        style={{ marginTop: 20 }}
        disabled={state === "busy"}
        onClick={stop}
      >
        Stop emails
      </button>
      {state === "error" && (
        <p role="alert" style={{ ...note, color: "var(--bad)" }}>
          That didn&rsquo;t work. Try again in a moment.
        </p>
      )}
    </>
  );
}
