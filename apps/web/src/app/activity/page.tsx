import { api } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { ApiDown } from "@/components/api-down";
import { Pages } from "@/components/pages";
import { offsetFor, PAGE_SIZE, pageFrom } from "@/lib/paging";
import { ActivityView } from "./activity-view";

export const dynamic = "force-dynamic";

export const metadata = { title: "Activity" };

export default async function ActivityPage({ searchParams }: PageProps<"/activity">) {
  const token = await requireToken();
  const page = pageFrom(await searchParams);
  const [activity, dead] = await Promise.all([
    api.activity(token, { limit: PAGE_SIZE, offset: offsetFor(page) }).catch(() => null),
    // Only on the first page, and never in the way of the list itself.
    page === 1 ? api.listDeadJobs(token).catch(() => null) : null,
  ]);
  if (!activity) return <ApiDown what="Activity" />;

  return (
    <>
      <ActivityView activity={activity} dead={dead?.items ?? []} />
      <Pages page={page} pageSize={PAGE_SIZE} total={activity.total} path="/activity" />
    </>
  );
}
