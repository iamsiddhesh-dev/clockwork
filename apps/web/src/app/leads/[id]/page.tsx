import { notFound } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { ApiDown } from "@/components/api-down";
import { PAGE_SIZE } from "@/lib/paging";
import { LeadView } from "./lead-view";

export const dynamic = "force-dynamic";

export const metadata = { title: "Lead" };

export default async function Page(props: PageProps<"/leads/[id]">) {
  const { id } = await props.params;
  const token = await requireToken();
  const [lead, ids, sources] = await Promise.all([
    api.getOpportunity(token, id).catch((err) => {
      if (err instanceof ApiError && [404, 422].includes(err.status)) notFound();
      return null;
    }),
    // Only for previous and next: without it the lead still reads.
    api
      .listOpportunities(token, { limit: PAGE_SIZE })
      .then(({ items }) => items.map((item) => item.id))
      .catch(() => []),
    api.listSources(token).catch(() => null),
  ]);
  if (!lead) return <ApiDown what="This lead" />;
  const source = sources?.find((s) => s.id === lead.opportunity.source_id)?.kind ?? null;
  return <LeadView key={id} {...lead} ids={ids} source={source} />;
}
