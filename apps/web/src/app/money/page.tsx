import { Suspense } from "react";
import { api, type Summary } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import Link from "next/link";
import { ApiDown, PageHead } from "@/components/ui";
import { MoneyBoard } from "./money-board";

export const dynamic = "force-dynamic";

export const metadata = { title: "Money" };

async function AiCost({ summary }: { summary: Promise<Summary | null> }) {
  const read = await summary;
  if (!read) return null;
  return (
    <Link href="/runs" className="cw-mono" style={{ fontSize: 11, color: "var(--quiet)" }}>
      AI cost today ${read.spent_today_usd.toFixed(4)} · per run in Runs →
    </Link>
  );
}

export default async function MoneyPage() {
  const token = await requireToken();

  // What the agent itself has cost, beside what clients owe. Optional, and
  // the slowest read here, so the board does not wait for it.
  const summary = api.summary(token).catch(() => null);

  const [quotes, invoices, deals] = await Promise.all([
    api.listQuotes(token).catch(() => null),
    api.listInvoices(token).catch(() => null),
    // Unpaginated on purpose: the board decides which deals are still
    // quotable by checking every deal against every live quote, so a
    // partial read here would offer to re-quote something already
    // quoted. See the /deals route's own note.
    api.listDeals(token).catch(() => null),
  ]);

  if (!quotes || !invoices || !deals) return <ApiDown what="Quotes and invoices" />;

  return (
    <>
      <PageHead
        kicker="What is quoted, owed and paid."
        title="Money"
        aside={
          <Suspense fallback={null}>
            <AiCost summary={summary} />
          </Suspense>
        }
      />
      <MoneyBoard initialQuotes={quotes} initialInvoices={invoices} deals={deals.items} />
    </>
  );
}
