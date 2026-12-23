import { redirect } from "next/navigation";

/** Overview became Today. Older links and bookmarks still land somewhere. */
export default function OverviewPage() {
  redirect("/today");
}
