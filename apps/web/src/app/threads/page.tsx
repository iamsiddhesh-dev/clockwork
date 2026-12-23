import Link from "next/link";
import { api } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { CheckReplies } from "@/components/check-replies";
import { ApiDown, Empty, PageHead } from "@/components/ui";
import { Pager } from "@/components/pager";
import { offsetFor, PAGE_SIZE, pageFrom } from "@/lib/paging";
import { CHANNEL_LABELS } from "@/lib/humanize";
import { LocalTime } from "@/components/local-time";

export const dynamic = "force-dynamic";

export const metadata = { title: "Clients" };

export default async function ThreadsPage({ searchParams }: PageProps<"/threads">) {
  const token = await requireToken();
  const page = pageFrom(await searchParams);
  const result = await api
    .listThreads(token, { limit: PAGE_SIZE, offset: offsetFor(page) })
    .catch(() => null);
  if (!result) return <ApiDown what="Clients" />;

  const { items: threads, total } = result;

  return (
    <>
      <PageHead
        kicker="What was said, one client at a time."
        title="Clients"
        aside={<CheckReplies />}
      />

      {threads.length === 0 ? (
        <Empty title="No conversations yet">
          One starts when a lead arrives or a pitch goes out.
        </Empty>
      ) : (
        <div className="cw-card" style={{ overflow: "hidden" }}>
          {threads.map((thread, index) => (
            <Link
              key={thread.id}
              href={`/threads/${thread.id}`}
              className="cw-row"
              style={{
                gap: 12,
                padding: "16px 20px",
                borderBottom: index === threads.length - 1 ? "none" : "1px solid var(--rim)",
              }}
            >
              <div style={{ flex: "1 1 220px", minWidth: 0 }}>
                <div style={{ fontSize: 15, fontWeight: thread.unread ? 600 : 400 }}>
                  {thread.contact_name ?? "Unknown contact"}
                  {thread.unread && (
                    <span style={{ marginLeft: 10, fontSize: 13, color: "var(--sub)" }}>New</span>
                  )}
                </div>
                <div className="cw-mono" style={{ marginTop: 5, fontSize: 11, color: "var(--quiet)" }}>
                  {thread.contact_email ?? "no email on file"} · {CHANNEL_LABELS[thread.channel] ?? "Conversation"}
                </div>
              </div>
              <div style={{ flex: "none", textAlign: "right" }}>
                <span
                  className="cw-status"
                  style={{
                    color: thread.spam_reason
                      ? "var(--warn)"
                      : thread.status === "open" ? "var(--ok)" : "var(--quiet)",
                  }}
                >
                  {thread.spam_reason ? "likely spam" : thread.status}
                </span>
                <div className="cw-mono" style={{ marginTop: 6, fontSize: 11, color: "var(--quiet)" }}>
                  {thread.last_message_at
                    ? <LocalTime iso={thread.last_message_at} />
                    : "no messages"}
                </div>
              </div>
            </Link>
          ))}
        </div>
      )}

      <Pager
        page={page}
        pageSize={PAGE_SIZE}
        total={total}
        noun="thread"
        basePath="/threads"
      />
    </>
  );
}
