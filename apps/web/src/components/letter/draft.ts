"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { accessToken } from "@/lib/account";

/**
 * Changing a letter. Leaving mid-edit keeps the edit: it is saved on the way
 * out, and kept in the browser until the api has it, so a closed tab or a lost
 * connection doesn't lose it either.
 */

const keyOf = (id: string) => `cw-draft-${id}`;

function recall(id: string): string | null {
  try {
    return window.localStorage.getItem(keyOf(id));
  } catch {
    return null;
  }
}

function keep(id: string, text: string | null) {
  try {
    if (text === null) window.localStorage.removeItem(keyOf(id));
    else window.localStorage.setItem(keyOf(id), text);
  } catch {
    /* private window: leaving still saves it */
  }
}

async function send(id: string, body: string) {
  await api.editApproval(await accessToken(), id, { body });
  keep(id, null);
}

export function useDraft({
  id,
  body,
  editable,
  onSaved,
}: {
  id: string;
  body: string;
  /** Whether it can still be changed: it is waiting for a decision. */
  editable: boolean;
  onSaved: () => void;
}) {
  /** Null when it is not being changed. */
  const [draft, setDraft] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // What leaving would have to save.
  const unsaved = useRef<string | null>(null);
  useEffect(() => {
    unsaved.current = draft !== null && draft !== body && draft.trim() ? draft : null;
  });
  useEffect(
    () => () => {
      if (unsaved.current !== null) void send(id, unsaved.current).catch(() => {});
    },
    [id],
  );

  // Text from a visit that ended before it was saved: carry on with it.
  useEffect(() => {
    const kept = recall(id);
    if (kept === null) return;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- only the browser has it
    if (editable && kept !== body) setDraft(kept);
    else keep(id, null);
    // Once, when the letter is opened.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  const change = useCallback(
    (text: string) => {
      setDraft(text);
      keep(id, text);
    },
    [id],
  );

  const cancel = useCallback(() => {
    keep(id, null);
    setDraft(null);
    setError(null);
  }, [id]);

  const save = useCallback(async () => {
    if (draft === null) return;
    if (draft === body) return cancel();
    if (!draft.trim()) return setError("The letter is empty.");
    setSaving(true);
    setError(null);
    try {
      await send(id, draft);
      setDraft(null);
      onSaved();
    } catch (err) {
      setError(`Not saved yet. ${(err as Error).message}`);
    } finally {
      setSaving(false);
    }
  }, [id, body, draft, cancel, onSaved]);

  return { draft, saving, error, start: () => setDraft(body), change, cancel, save };
}
