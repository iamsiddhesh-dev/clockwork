import { api } from "@/lib/api";
import { requireToken } from "@/lib/account-server";
import { ApiDown, PageHead } from "@/components/ui";
import { OpportunityList } from "./opportunity-list";

export const dynamic = "force-dynamic";

export const metadata = { title: "Opportunities" };

const SOURCE_LABEL: Record<string, string> = {
  hacker_news: "hn",
  remotive: "remotive",
  remoteok: "remoteok",
};

/** Rows per page. Each card is tall -- title, rationale, evidence, the
 *  posting itself -- so ten is already a long scroll, and twenty would be
 *  the kind of page people stop reading a third of the way down. */
const PAGE_SIZE = 10;

export default async function OpportunitiesPage() {
  const token = await requireToken();

  // The list is deliberately NOT caught into an empty array: see ApiDown.
  // Sources, stats and profile can fail softly (they only decorate), but the
  // list itself must never render an empty state it did not actually read.
  // `null` from any of them means the call FAILED; an empty list or an empty
  // profile means the answer really is "none". Collapsing those together
  // is what made this screen announce "No profile yet" over a workspace
  // that plainly had one, which is the same class of lie as an empty
  // state rendered from a failed fetch.
  const [first, sources, profile, stats] = await Promise.all([
    api.listOpportunities(token, { limit: PAGE_SIZE }).catch(() => null),
    api.listSources(token).catch(() => null),
    api.getProfile(token).catch(() => null),
    // Counted in the database over every row, not over the ten on
    // screen: a header that reads "10 sourced" on a workspace holding
    // eighty-four is a worse lie than no header.
    api.opportunityStats(token).catch(() => null),
  ]);

  if (!first) return <ApiDown what="Opportunities" />;

  const perSource = (sources ?? [])
    .map((source) => `${SOURCE_LABEL[source.kind] ?? source.kind} ${stats?.by_source[source.id] ?? 0}`)
    .join(" · ");

  return (
    <>
      <PageHead
        kicker="Opportunities"
        title="Scored against your portfolio"
        aside={
          <p
            className="cw-mono"
            style={{
              margin: 0,
              fontSize: 11,
              lineHeight: 1.6,
              color: "var(--quiet)",
              textAlign: "right",
            }}
          >
            {stats ? `${stats.total} sourced · ${stats.scored} scored` : "—"}
            {stats && perSource ? (
              <>
                <br />
                {perSource}
              </>
            ) : null}
          </p>
        }
      />
      <OpportunityList
        initial={first.items}
        total={first.total}
        pageSize={PAGE_SIZE}
        sources={sources ?? []}
        // Over the whole workspace, so it comes with the header's counts and
        // is re-read with them. Undefined if they could not be fetched.
        toScore={stats?.to_score}
        // Undefined rather than false when the profile could not be
        // fetched, so the "you have no profile" banner only appears when
        // that is actually known to be true.
        hasProfile={profile === null ? undefined : Boolean(profile.name)}
      />
    </>
  );
}
