"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Mark } from "@/components/shell/logo";
import { PARTS } from "./parts";
import { TryDemo } from "./try-demo";

/** The top of the front page. Its own way into the demo shows once the one in
 *  the first screen has been scrolled past. */
export function Bar() {
  const bar = useRef<HTMLElement>(null);
  const [past, setPast] = useState(false);

  useEffect(() => {
    const first = document.getElementById("start");
    if (!first) return;
    const observer = new IntersectionObserver(
      ([entry]) => setPast(!entry.isIntersecting && entry.boundingClientRect.top < 100),
      { rootMargin: `-${bar.current!.offsetHeight}px 0px 0px` },
    );
    observer.observe(first);
    return () => observer.disconnect();
  }, []);

  return (
    <header className="f-bar" ref={bar} data-past={past}>
      <div className="f-wrap">
        <a className="logo" href="#top">
          <Mark />
          Clockwork
        </a>
        <nav aria-label="Main">
          {PARTS.map(({ href, label }) => (
            <a key={href} href={href}>
              {label}
            </a>
          ))}
        </nav>
        <div className="f-ways">
          <Link className="btn quiet" href="/signin">
            Sign in
          </Link>
          <TryDemo className="btn yes" />
        </div>
      </div>
    </header>
  );
}
