"use client";

import { usePathname } from "next/navigation";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Band } from "./band";
import { DecisionsProvider } from "./decisions";
import { Finder } from "./finder";
import { Rail, Tabs } from "./rail";
import { ShellProvider } from "./shell-context";
import { ToastsProvider } from "./toasts";
import { wayBetween } from "./way";
import { arriveAt } from "../door/sweep";

/** Pages without the frame. The front page and the two legal ones are for
 *  anyone, setting up is a one-way corridor that ends in its own buttons,
 *  sign-in has no workspace yet, and the intake form and the opt-out page are
 *  read by someone else's client. */
const BARE = ["/welcome", "/privacy", "/terms", "/onboarding", "/signin", "/intake/", "/stop/"];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  // The bare address shows the front page. Signed in, it only leads on to one.
  if (pathname === "/" || BARE.some((prefix) => pathname.startsWith(prefix))) {
    return <div className="bare">{children}</div>;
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

  // In from outside: the door's orange panel becomes the band.
  const frame = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const band = frame.current?.querySelector(".band");
    if (band) arriveAt(band);
  }, []);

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
    <div className="app" ref={frame}>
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

  return (
    <div className="page" key={pathname} ref={box} tabIndex={-1}>
      {children}
    </div>
  );
}
