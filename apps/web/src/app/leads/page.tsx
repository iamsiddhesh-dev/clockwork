import { api } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { ApiDown } from "@/components/api-down";
import { Pages } from "@/components/pages";
import { offsetFor, PAGE_SIZE, pageFrom } from "@/lib/paging";
import { LeadsView } from "./leads-view";

export const dynamic = "force-dynamic";

export const metadata = { title: "Leads" };

export default async function LeadsPage({ searchParams }: PageProps<"/leads">) {
  const token = await requireToken();
  const page = pageFrom(await searchParams);
  // The list must be read, or nothing is said about it. The rest only adds to
  // it: null means the call failed, which is not the same as none.
  const [list, stats, sources, profile] = await Promise.all([
    api.listOpportunities(token, { limit: PAGE_SIZE, offset: offsetFor(page) }).catch(() => null),
    api.opportunityStats(token).catch(() => null),
    api.listSources(token).catch(() => null),
    api.getProfile(token).catch(() => undefined),
  ]);
  if (!list) return <ApiDown what="Leads" />;

  const looked = (sources ?? [])
    .map((source) => source.last_fetched_at)
    .filter((at): at is string => at !== null)
    .sort()
    .at(-1);

  return (
    <>
      <LeadsView
        leads={list.items}
        total={list.total}
        worth={stats?.worth ?? null}
        looked={looked ?? null}
        hasProfile={profile === undefined ? undefined : Boolean(profile?.name)}
      />
      <Pages page={page} pageSize={PAGE_SIZE} total={list.total} path="/leads" />
    </>
  );
}
