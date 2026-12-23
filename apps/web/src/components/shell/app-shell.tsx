"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Band } from "./band";
import { DecisionsProvider } from "./decisions";
import { Finder } from "./finder";
import { pageAt, redrawn } from "./nav";
import { Rail, Tabs } from "./rail";
import { ShellProvider, useShell } from "./shell-context";
import { ToastsProvider } from "./toasts";
import { wayBetween } from "./way";

/** Pages without the frame. Setting up is a one-way corridor that ends in its
 *  own buttons, sign-in has no workspace yet, and the intake form and the
 *  opt-out page are read by someone else's client. */
const BARE = ["/onboarding", "/signin", "/intake/", "/stop/"];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  if (BARE.some((prefix) => pathname.startsWith(prefix))) {
    return (
      <div className="bare">
        <div>{children}</div>
      </div>
    );
  }
  return (
    <ShellProvider>
      <ToastsProvider>
        <DecisionsProvider>
          <Frame>{children}</Frame>
        </DecisionsProvider>
      </ToastsProvider>
    </ShellProvider>
  );
}

function Frame({ children }: { children: React.ReactNode }) {
  const [finding, setFinding] = useState(false);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setFinding(true);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  return (
    <div className="app">
      <Rail onFind={() => setFinding(true)} />
      <main>
        <Band />
        <Page>{children}</Page>
      </main>
      <Tabs />
      <Finder open={finding} onClose={() => setFinding(false)} />
    </div>
  );
}

function Page({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const box = useRef<HTMLDivElement>(null);
  const from = useRef(pathname);

  // Before the new page is painted: which way it comes in, and the keyboard
  // starts from it rather than from the link that was pressed.
  useLayoutEffect(() => {
    if (from.current === pathname || !box.current) return;
    box.current.dataset.way = wayBetween(from.current, pathname);
    from.current = pathname;
    box.current.focus({ preventScroll: true });
  }, [pathname]);

  const old = !redrawn(pathname);
  return (
    <div className={old ? "page old" : "page"} key={pathname} ref={box} tabIndex={-1}>
      {old && <Parts pathname={pathname} />}
      {children}
    </div>
  );
}

function Parts({ pathname }: { pathname: string }) {
  const { summary } = useShell();
  const parts = pageAt(pathname)?.parts?.filter((part) => !part.owner || summary?.owner);
  if (!parts || !parts.some((part) => part.href === pathname)) return null;
  return (
    <nav className="parts" aria-label="In this page">
      {parts.map((part) => (
        <Link key={part.href} href={part.href} aria-current={part.href === pathname ? "page" : undefined}>
          {part.label}
        </Link>
      ))}
    </nav>
  );
}
