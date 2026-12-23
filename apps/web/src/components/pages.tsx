import Link from "next/link";
import { pageHref } from "@/lib/paging";

/** Older and newer, under a list that has more than one page. */
export function Pages({
  page,
  pageSize,
  total,
  path,
}: {
  page: number;
  pageSize: number;
  total: number;
  path: string;
}) {
  const last = Math.max(1, Math.ceil(total / pageSize));
  if (last === 1) return null;
  return (
    <nav className="pages" aria-label="Pages">
      <span>
        Page {page} of {last}
      </span>
      {page > 1 && (
        <Link className="btn" href={pageHref(path, page - 1)}>
          Back
        </Link>
      )}
      {page < last && (
        <Link className="btn" href={pageHref(path, page + 1)}>
          Next
        </Link>
      )}
    </nav>
  );
}
