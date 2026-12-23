"use client";

import {
  createContext,
  startTransition,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useRouter } from "next/navigation";
import { api, type Approval } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { followRun } from "@/lib/follow-run";
import { addressee, letterKind } from "@/lib/words";
import { useShell } from "./shell-context";
import { useToasts } from "./toasts";

/**
 * Yes, no, and taking either back, from any page.
 *
 * A yes is held by the api for ten seconds before anything happens, so what
 * is here is only what the screen says meanwhile: closing the tab neither
 * sends sooner nor loses the yes. It lives in the frame because the message
 * with its Undo outlasts the page the letter was on.
 *
 * `decided` holds what was just pressed until the pages have read it back.
 */

type Letter = Pick<Approval, "id" | "action_type" | "contact_name" | "chase_count" | "delivery">;
type Status = Approval["status"];

type DecisionsValue = {
  /** A letter's status, counting what was pressed a moment ago. */
  statusOf: (card: { id: string; status: Status }) => Status;
  approve: (letter: Letter) => void;
  reject: (letter: Letter) => void;
  undo: (letter: Letter) => void;
};

const DecisionsContext = createContext<DecisionsValue | null>(null);

const HOLD_MS = 10_000;
/** A worker can take a minute to pick a letter up after its hold. */
const SENDING_MS = 120_000;
const DONE_MS = 3_500;
const REJECTED_MS = 7_000;
const TROUBLE_MS = 9_000;

export function DecisionsProvider({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const { refreshSummary } = useShell();
  const { show, hide } = useToasts();
  const [decided, setDecided] = useState<Record<string, Status>>({});
  const following = useRef(new Map<string, AbortController>());

  useEffect(() => {
    const all = following.current;
    return () => all.forEach((each) => each.abort());
  }, []);

  const press = useCallback((id: string, status: Status) => {
    setDecided((was) => ({ ...was, [id]: status }));
  }, []);

  /** The api has it: read the pages again, and stop saying it from here in
   *  the same step, so nothing flickers back. */
  const settle = useCallback(
    (id: string) => {
      startTransition(() => {
        router.refresh();
        setDecided((was) => {
          const rest = { ...was };
          delete rest[id];
          return rest;
        });
      });
      refreshSummary();
    },
    [router, refreshSummary],
  );

  const undo = useCallback(
    async (letter: Letter) => {
      const { id } = letter;
      press(id, "pending");
      hide(id);
      try {
        await api.undo(await accessToken(), id);
        following.current.get(id)?.abort();
      } catch (err) {
        show({ id, mark: "bad", text: (err as Error).message, ms: TROUBLE_MS });
      }
      settle(id);
    },
    [press, hide, show, settle],
  );

  /** Wait for the letter to go, and say what came of it. */
  const follow = useCallback(
    async (letter: Letter, runId: string) => {
      const { id } = letter;
      const leaving = new AbortController();
      following.current.set(id, leaving);
      const to = addressee(letter.action_type, letter.contact_name);
      const link = { href: `/approvals/${id}`, label: "Open" };
      try {
        await followRun(runId, { signal: leaving.signal });
        const { approval } = await api.getApproval(await accessToken(), id);
        if (leaving.signal.aborted) return;
        if (approval.status === "executed") {
          const text =
            approval.delivered_via === "gmail"
              ? `Sent to ${to}`
              : `Approved. This one is yours to send to ${to}`;
          const ms = approval.delivered_via === "gmail" ? DONE_MS : TROUBLE_MS;
          show({ id, mark: "done", text, ms, link: approval.delivered_via === "gmail" ? undefined : link });
        } else if (approval.status === "failed") {
          show({ id, mark: "bad", text: `It couldn’t be sent to ${to}`, ms: TROUBLE_MS, link });
        } else if (approval.status === "pending" && approval.last_error) {
          show({ id, mark: "bad", text: `Not sent to ${to}`, ms: TROUBLE_MS, link });
        } else {
          hide(id);
        }
        settle(id);
      } catch {
        /* taken back, or the stream was lost: the pages still know */
      } finally {
        if (following.current.get(id) === leaving) following.current.delete(id);
      }
    },
    [show, hide, settle],
  );

  const approve = useCallback(
    async (letter: Letter) => {
      const { id } = letter;
      const to = addressee(letter.action_type, letter.contact_name);
      press(id, "held");
      // Undo is offered once there is something to take back.
      const text = letter.delivery?.transport === "gmail" ? `Sending to ${to}` : `Approved, for ${to}`;
      show({ id, mark: "held", text, ms: SENDING_MS });
      try {
        const { run_id, held_for } = await api.approve(await accessToken(), id);
        show({
          id,
          mark: "held",
          text,
          ms: SENDING_MS,
          drainMs: held_for * 1000 || HOLD_MS,
          undo: () => void undo(letter),
        });
        settle(id);
        void follow(letter, run_id);
      } catch (err) {
        show({ id, mark: "bad", text: `Not approved. ${(err as Error).message}`, ms: TROUBLE_MS });
        settle(id);
      }
    },
    [press, show, settle, follow, undo],
  );

  const reject = useCallback(
    async (letter: Letter) => {
      const { id } = letter;
      press(id, "rejected");
      try {
        await api.reject(await accessToken(), id);
        show({
          id,
          mark: "next",
          text: `${letterKind(letter.action_type)} rejected`,
          ms: REJECTED_MS,
          undo: () => void undo(letter),
        });
      } catch (err) {
        show({ id, mark: "bad", text: `Not rejected. ${(err as Error).message}`, ms: TROUBLE_MS });
      }
      settle(id);
    },
    [press, show, settle, undo],
  );

  const value = useMemo<DecisionsValue>(
    () => ({
      statusOf: (card) => decided[card.id] ?? card.status,
      approve: (letter) => void approve(letter),
      reject: (letter) => void reject(letter),
      undo: (letter) => void undo(letter),
    }),
    [decided, approve, reject, undo],
  );
  return <DecisionsContext.Provider value={value}>{children}</DecisionsContext.Provider>;
}

export function useDecisions(): DecisionsValue {
  const decisions = useContext(DecisionsContext);
  if (!decisions) throw new Error("useDecisions must be used inside <DecisionsProvider>");
  return decisions;
}
