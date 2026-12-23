import type { Approval } from "@/lib/api";
import { whenApproved } from "@/lib/words";

/** One note beside a page: a short heading and what it says. */
export function Note({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div>
      <h3>{title}</h3>
      <p>{children}</p>
    </div>
  );
}

/** What saying yes does and how the letter travels, or why it did not go. */
export function ApprovalNotes({ approval, status }: { approval: Approval; status: Approval["status"] }) {
  const { delivery } = approval;
  const waiting = status === "pending";
  return (
    <>
      {waiting && <Note title="When you approve">{whenApproved(approval)}</Note>}
      {waiting && delivery && !delivery.blocked && (
        <Note title="How it goes">
          {delivery.transport === "gmail"
            ? `By Gmail from ${delivery.sent_from}, as “${delivery.subject}”, with a link to opt out at the end.`
            : `${delivery.why_not ?? ""} Approving records it, and you send it yourself.`.trim()}
        </Note>
      )}
      {status === "failed" && (
        <Note title="Why it didn’t go">{approval.delivery_error ?? "Gmail didn’t accept it."}</Note>
      )}
    </>
  );
}
