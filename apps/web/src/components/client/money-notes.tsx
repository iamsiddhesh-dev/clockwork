"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { api, type ClientPage, type MoneyRow } from "@/lib/api";
import { accessToken } from "@/lib/account";
import { outcomeOf, unfinished, useWork } from "@/lib/use-work";
import { daysLate, shortDay } from "@/lib/when";
import { amountText, howMany } from "@/lib/words";
import { useShell } from "@/components/shell/shell-context";
import { useToasts } from "@/components/shell/toasts";
import { useInBrowser } from "@/components/when";

/**
 * What a client was quoted and owes, and what the freelancer records about it.
 * Only a person says a client agreed or paid: the agent has no way to.
 */
export function MoneyNotes({ page }: { page: ClientPage }) {
  const { money, deal, can_quote, now } = page;
  const router = useRouter();
  const inBrowser = useInBrowser();
  const { refreshSummary } = useShell();
  const { show, hide } = useToasts();
  const [busy, setBusy] = useState(false);
  const fail = (text: string) => show({ id: "money", mark: "bad", text, ms: 9000 });
  const { working, track } = useWork(fail);
  const day = (iso: string) => shortDay(new Date(iso), inBrowser ? undefined : "UTC");

  function read() {
    router.refresh();
    refreshSummary();
  }

  async function record(said: string, write: (token: string) => Promise<unknown>) {
    setBusy(true);
    try {
      await write(await accessToken());
      show({ id: "money", mark: "done", text: said, ms: 7000 });
    } catch (err) {
      fail((err as Error).message);
    }
    read();
    setBusy(false);
  }

  /** Kept by the frame's messages, so Undo works from any page. */
  async function markPaid(row: MoneyRow) {
    const id = `paid:${row.id}`;
    setBusy(true);
    try {
      const { paid_at } = await api.markInvoicePaid(await accessToken(), row.id);
      show({
        id,
        mark: "done",
        text: "Marked as paid",
        ms: 7000,
        undo: () => void undoPaid(id, row.id, paid_at!),
      });
    } catch (err) {
      fail((err as Error).message);
    }
    read();
    setBusy(false);
  }

  async function undoPaid(id: string, invoiceId: string, paidAt: string) {
    hide(id);
    try {
      await api.undoInvoicePaid(await accessToken(), invoiceId, paidAt);
    } catch (err) {
      show({ id, mark: "bad", text: (err as Error).message, ms: 9000 });
    }
    read();
  }

  /** Writing takes the model a while: the api answers at once, and this follows. */
  function draft(key: string, queue: (token: string) => Promise<{ run_id: string }>) {
    return track(key, "Writing", async ({ follow }) => {
      const { run_id } = await queue(await accessToken());
      const { run } = await follow(run_id);
      const trouble = unfinished(run, {
        failed: "Couldn’t write it.",
        waiting: "Still writing. It will wait for you here.",
      });
      if (trouble?.failed) fail(trouble.text);
      else show({ id: "money", mark: "done", text: trouble?.text ?? outcomeOf(run), ms: 7000 });
      read();
    });
  }

  function invoiceNote(row: MoneyRow) {
    const amount = amountText(row.amount, row.currency);
    const waiting = row.letter_status !== null && row.letter_status !== "failed";
    if (row.status === "paid") {
      return `${amount}, paid on ${day(row.paid_at!)}.`;
    }
    if (row.status === "draft") return `${amount}, not sent yet.`;
    if (!row.due_at) return `${amount}, not paid yet.`;
    const late = new Date(row.due_at) < new Date(now) ? daysLate(row.due_at, now) : 0;
    return (
      `${amount}, due ${day(row.due_at)}.` +
      (late ? ` ${howMany(late, "day")} late.` : "") +
      (row.chase_count && !waiting ? ` ${howMany(row.chase_count, "reminder")} sent.` : "")
    );
  }

  return (
    <>
      {money
        // A quote still waiting for a yes is the letter on the page.
        .filter((row) => !(row.kind === "quote" && row.status === "draft"))
        .map((row) =>
        row.kind === "invoice" ? (
          <div key={row.id}>
            <h3>Invoice {row.number}</h3>
            <p>{invoiceNote(row)}</p>
            {row.status === "sent" && (
              <div className="acts">
                <button
                  type="button"
                  className="btn"
                  disabled={busy}
                  onClick={() => void markPaid(row)}
                >
                  Mark as paid
                </button>
                {row.letter_status === null && (
                  <button
                    type="button"
                    className="btn quiet"
                    disabled={working[row.id] !== undefined}
                    onClick={() => void draft(row.id, (token) => api.chaseInvoice(token, row.id))}
                  >
                    {working[row.id] ?? "Write a reminder"}
                  </button>
                )}
              </div>
            )}
          </div>
        ) : (
          <div key={row.id}>
            <h3>Quote</h3>
            <p>
              {amountText(row.amount, row.currency)},{" "}
              {row.status === "sent"
                  ? `sent ${day(row.at)}.`
                  : row.status === "expired"
                    ? "no longer valid."
                  : `they said yes on ${day(row.at)}.`}
            </p>
            {(row.status === "sent" || row.status === "expired") && (
              <div className="acts">
                <button
                  type="button"
                  className="btn"
                  disabled={busy}
                  onClick={() => record("They said yes", (token) => api.acceptQuote(token, row.id))}
                >
                  They said yes
                </button>
                <button
                  type="button"
                  className="btn quiet"
                  disabled={busy}
                  onClick={() => record("Closed as lost", (token) => api.declineQuote(token, row.id))}
                >
                  They said no
                </button>
              </div>
            )}
            {row.status === "accepted" && (
              <div className="acts">
                <button
                  type="button"
                  className="btn ink"
                  disabled={busy}
                  onClick={() =>
                    record("The invoice is waiting for your yes", (token) => api.invoiceQuote(token, row.id))
                  }
                >
                  Write the invoice
                </button>
              </div>
            )}
          </div>
        ),
      )}
      {can_quote && deal && (
        <div>
          <h3>Price</h3>
          <p>No quote yet. You read it before it goes anywhere.</p>
          <div className="acts">
            <button
              type="button"
              className="btn"
              disabled={working.quote !== undefined}
              onClick={() => void draft("quote", (token) => api.quoteDeal(token, deal.id))}
            >
              {working.quote ?? "Write a quote"}
            </button>
          </div>
        </div>
      )}
    </>
  );
}
