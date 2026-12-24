import { notFound } from "next/navigation";
import { api, ApiError } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { ApiDown } from "@/components/api-down";
import { LetterView } from "./letter-view";

/**
 * One letter, opened from Today or from Approvals: the same page under
 * either, so back, previous and next stay in the list it was opened from.
 */
export async function LetterPage({ id, from }: { id: string; from: "today" | "approvals" }) {
  const token = await requireToken();
  const [letter, waiting] = await Promise.all([
    api.getApproval(token, id).catch((err) => {
      if (err instanceof ApiError && [404, 422].includes(err.status)) notFound();
      return null;
    }),
    // Only for previous and next: without it the letter still reads.
    from === "today"
      ? api
          .today(token)
          .then(({ needs }) =>
            needs.filter((n) => n.kind === "letter").map((n) => ({ id: n.id, name: n.name })),
          )
          .catch(() => [])
      : api
          .listApprovals(token)
          .then((all) => all.map((a) => ({ id: a.id, name: a.contact_name })))
          .catch(() => []),
  ]);
  if (!letter) return <ApiDown what="This letter" />;
  return <LetterView letter={letter} waiting={waiting} from={from} />;
}
