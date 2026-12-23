import { Suspense } from "react";
import { api, type Approval } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { ApiDown, PageHead } from "@/components/ui";
import { ApprovalInbox } from "./approval-inbox";
import { ApprovalHistory } from "./approval-history";

export const dynamic = "force-dynamic";

export const metadata = { title: "Approvals" };

async function History({ decided }: { decided: Promise<Approval[]> }) {
  return <ApprovalHistory decided={await decided} />;
}

export default async function ApprovalsPage() {
  const token = await requireToken();
  // Decoration, not the point of the page: asked for at the same time, sent
  // to the browser when it arrives, and if it can't load the inbox still must.
  const decided = api.listApprovals(token, "decided").catch(() => []);
  const approvals = await api.listApprovals(token).catch(() => null);
  if (!approvals) return <ApiDown what="The approval inbox" />;

  return (
    <>
      <PageHead
        kicker="Requires approval"
        kickerColor="var(--orange-ink)"
        title={
          approvals.length === 0
            ? "Nothing waiting on you"
            : `${approvals.length} client-facing action${approvals.length === 1 ? "" : "s"}`
        }
      />
      <ApprovalInbox initialApprovals={approvals} />
      <Suspense fallback={null}>
        <History decided={decided} />
      </Suspense>
    </>
  );
}
