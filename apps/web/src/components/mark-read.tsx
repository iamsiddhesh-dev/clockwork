"use client";

import { useEffect } from "react";
import { api } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { useShell } from "./shell/shell-context";

/** Opening a conversation reads it, up to the last message shown here: one
 *  that arrives while it is open still counts as new. */
export function MarkRead({ threadId, messageId }: { threadId: string; messageId: string | undefined }) {
  const { refreshSummary } = useShell();
  useEffect(() => {
    if (!messageId) return;
    accessToken()
      .then((token) => api.markRead(token, threadId, messageId))
      .then(refreshSummary)
      .catch(() => {
        /* it stays unread, and the next look tries again */
      });
  }, [threadId, messageId, refreshSummary]);
  return null;
}
