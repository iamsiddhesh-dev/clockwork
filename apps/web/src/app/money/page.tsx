import { api } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { ApiDown } from "@/components/api-down";
import { MoneyView } from "./money-view";

export const dynamic = "force-dynamic";

export const metadata = { title: "Money" };

export default async function MoneyPage() {
  const token = await requireToken();
  const money = await api.money(token).catch(() => null);
  if (!money) return <ApiDown what="Quotes and invoices" />;
  return <MoneyView rows={money.rows} now={money.now} />;
}
