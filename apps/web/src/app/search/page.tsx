import { Suspense } from "react";
import { requireToken } from "@/lib/account-server";
import { PageHead } from "@/components/ui";
import { SearchView } from "./search-view";

export const dynamic = "force-dynamic";

export const metadata = { title: "Search" };

export default async function SearchPage() {
  // Gate on the sign-in even though the view fetches client-side --
  // otherwise a signed-out visitor gets an empty search box instead of
  // being sent to /signin.
  await requireToken();

  return (
    <>
      <PageHead kicker="Everything, in one list." title="Search" />
      {/* useSearchParams needs a Suspense boundary to prerender. */}
      <Suspense fallback={null}>
        <SearchView />
      </Suspense>
    </>
  );
}
