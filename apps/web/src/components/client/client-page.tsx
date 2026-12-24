import { notFound } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { ApiDown } from "@/components/api-down";
import { ClientView } from "./client-view";

/**
 * One client, opened from Clients or from Money: the same page under either,
 * so back, previous and next stay in the list it was opened from.
 */
export async function ClientPage({ id, from }: { id: string; from: "clients" | "money" }) {
  const token = await requireToken();
  const [client, ids] = await Promise.all([
    api.getClient(token, id).catch((err) => {
      if (err instanceof ApiError && [404, 422].includes(err.status)) notFound();
      return null;
    }),
    // Only for previous and next: without it the page still reads.
    from === "clients"
      ? api
          .listClients(token)
          .then(({ rows }) => rows.map((row) => row.id))
          .catch(() => [])
      : api
          .money(token)
          .then(({ rows }) => [...new Set(rows.map((row) => row.thread_id))])
          .catch(() => []),
  ]);
  if (!client) return <ApiDown what="This client" />;
  return <ClientView key={id} page={client} ids={ids} from={from} />;
}
