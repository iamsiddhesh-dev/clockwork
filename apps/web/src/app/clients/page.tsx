import { api } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { ApiDown } from "@/components/api-down";
import { ClientsView } from "./clients-view";

export const dynamic = "force-dynamic";

export const metadata = { title: "Clients" };

export default async function ClientsPage() {
  const token = await requireToken();
  const clients = await api.listClients(token).catch(() => null);
  if (!clients) return <ApiDown what="Clients" />;
  return <ClientsView rows={clients.rows} now={clients.now} />;
}
