import { api } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { ApiDown } from "@/components/api-down";
import { ApprovalsView } from "./approvals-view";

export const dynamic = "force-dynamic";

export const metadata = { title: "Approvals" };

export default async function ApprovalsPage() {
  const token = await requireToken();
  const [waiting, sending, decided, { now }] = await Promise.all([
    api.listApprovals(token).catch(() => null),
    // The rest is beside the point of the page: without it, the letters that
    // wait still show.
    api.listApprovals(token, "sending").catch(() => []),
    api.listApprovals(token, "decided").catch(() => []),
    api.clock(token).catch(() => ({ now: new Date().toISOString() })),
  ]);
  if (!waiting) return <ApiDown what="Approvals" />;
  return <ApprovalsView waiting={waiting} sending={sending} decided={decided} now={now} />;
}
