/** How letters, amounts and counts are said. Used by server and client. */

import type { Approval } from "./api";
import { approvalEffects } from "./humanize";

const NUMBERS = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"];

/** "Two", "14". */
export function numberWord(n: number): string {
  return String(NUMBERS[n] ?? n);
}

/** "Two letters", "One thing", "14 leads". */
export function howMany(n: number, one: string, many = `${one}s`): string {
  return `${NUMBERS[n] ?? n} ${n === 1 ? one : many}`;
}

/** "$11,400", with cents only when there are some. */
export function amountText(amount: number | null, currency: string | null): string {
  if (amount === null) return "";
  return amount.toLocaleString("en-US", {
    style: "currency",
    currency: currency ?? "USD",
    minimumFractionDigits: Number.isInteger(amount) ? 0 : 2,
  });
}

const LETTERS: Record<string, string> = {
  send_email: "Reply",
  send_pitch: "Pitch",
  send_quote: "Quote",
  send_invoice: "Invoice",
  send_payment_chase: "Reminder",
};

/** What kind of letter it is. A reminder says which one. */
export function letterKind(action: string | null, chased?: number | null): string {
  const kind = LETTERS[action ?? ""] ?? "Letter";
  return action === "send_payment_chase" && chased ? `${kind} ${chased + 1}` : kind;
}

export function initials(name: string | null | undefined): string {
  const words = (name ?? "").trim().split(/\s+/).filter(Boolean);
  if (!words.length) return "";
  return (words[0][0] + (words.length > 1 ? words.at(-1)![0] : "")).toUpperCase();
}

export function firstName(name: string | null): string {
  return name?.trim().split(/\s+/)[0] || "the client";
}

/** Who a letter is for: a person by first name, a posting by its own. */
export function addressee(action: string | null, name: string | null): string {
  return action === "send_pitch" ? name?.trim() || "the client" : firstName(name);
}

/** What a letter is about, after its kind: the work, or the invoice. */
export function letterAbout(
  card: Pick<Approval, "invoice_number" | "opportunity_title" | "work">,
): string {
  return card.invoice_number ?? card.work ?? card.opportunity_title ?? "";
}

/** What saying yes does, as one paragraph. */
export function whenApproved(
  card: Pick<Approval, "action_type" | "state_diff" | "amount" | "currency">,
): string {
  const amount = amountText(card.amount, card.currency);
  const diff = amount ? { ...card.state_diff, total: amount, amount } : card.state_diff;
  return approvalEffects(card.action_type, diff).join(" ");
}
