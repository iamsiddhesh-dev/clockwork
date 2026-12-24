import type { Deal } from "@/lib/api";
import type { LineMark } from "@/components/lines";

const STAGES = ["Enquiry", "Talking", "Quote", "Invoice", "Paid"];

// A deal is won when its invoice is paid.
const OF_DEAL: Record<Deal["stage"], number> = { new: 0, qualified: 1, quoted: 2, won: 4, lost: -1 };
const OF_LETTER: Record<string, number> = { send_quote: 2, send_invoice: 3, send_payment_chase: 3 };

/** How far the work with this client is: null when there is none yet, or it
 *  came to nothing. `action` is the letter waiting, or the latest thing owed. */
function stageOf(deal: Pick<Deal, "stage"> | null, action: string | null, paid: boolean): number | null {
  if (!deal || deal.stage === "lost") return null;
  if (paid) return 4;
  return Math.max(OF_DEAL[deal.stage], OF_LETTER[action ?? ""] ?? 0);
}

export function Stage({
  deal,
  action,
  paid,
  mark,
}: {
  deal: Pick<Deal, "stage"> | null;
  action: string | null;
  paid: boolean;
  mark: LineMark;
}) {
  const at = stageOf(deal, action, paid);
  if (at === null) return null;
  return (
    <ol className="stage" style={{ "--p": at / 4 } as React.CSSProperties}>
      {STAGES.map((name, i) => (
        <li
          key={name}
          className={i < at ? "past" : i === at ? "now" : ""}
          aria-current={i === at ? "step" : undefined}
        >
          <i className={`mark ${i < at || at === 4 ? "done" : i === at ? mark : "next"}`} />
          {name}
        </li>
      ))}
    </ol>
  );
}
