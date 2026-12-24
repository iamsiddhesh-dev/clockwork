import { api } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { ApiDown } from "@/components/api-down";
import { TodayView } from "./today-view";

export const dynamic = "force-dynamic";

export const metadata = { title: "Today" };

export default async function TodayPage() {
  const token = await requireToken();
  const today = await api.today(token).catch(() => null);
  if (!today) return <ApiDown what="Today" />;
  return <TodayView today={today} />;
}
