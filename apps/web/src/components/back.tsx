"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { goingBack } from "./shell/way";

/**
 * The way back to the list a page was opened from, and on to its neighbours.
 * Escape goes back too, unless a letter is being edited: that leaves the edit.
 */
export function Back({
  href,
  label,
  ids,
  id,
  noun,
}: {
  href: string;
  label: string;
  /** The list, in its order, to step through. */
  ids: string[];
  id: string;
  noun: string;
}) {
  const router = useRouter();
  // The list as it was when this was opened: deciding here must not renumber it.
  const [list] = useState(ids);
  const at = list.indexOf(id);
  const beside = (by: number) => `${href}/${list[(at + by + list.length) % list.length]}`;

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "Escape" || event.ctrlKey || event.metaKey || event.altKey) return;
      if (document.querySelector('dialog[open], .letter[data-editing="true"]')) return;
      router.push(href);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [router, href]);

  return (
    <div className="back">
      <Link className="btn quiet" href={href}>
        {label}
      </Link>
      {at >= 0 && list.length > 1 && (
        <div>
          <span>
            {at + 1} of {list.length}
          </span>
          <Link className="btn" href={beside(-1)} aria-label={`Previous ${noun}`} onClick={goingBack} />
          <Link className="btn" href={beside(1)} aria-label={`Next ${noun}`} />
        </div>
      )}
    </div>
  );
}
