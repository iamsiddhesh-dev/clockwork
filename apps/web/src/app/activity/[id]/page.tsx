import { notFound } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { ApiDown } from "@/components/api-down";
import { RunView } from "./run-view";

export const dynamic = "force-dynamic";

export const metadata = { title: "Activity" };

export default async function Page(props: PageProps<"/activity/[id]">) {
  const { id } = await props.params;
  const token = await requireToken();
  const [run, ids] = await Promise.all([
    api.getActivity(token, id).catch((err) => {
      if (err instanceof ApiError && [404, 422].includes(err.status)) notFound();
      return null;
    }),
    // Only for previous and next: without it the run still reads.
    api
      .activity(token, { limit: 20 })
      .then(({ rows }) => rows.map((row) => row.id))
      .catch(() => []),
  ]);
  if (!run) return <ApiDown what="This run" />;
  return <RunView key={id} run={run} ids={ids} />;
}
