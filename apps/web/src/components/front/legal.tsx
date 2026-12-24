import Link from "next/link";
import { Mark } from "@/components/shell/logo";
import { LEGAL_DATE, OPERATOR } from "@/lib/operator";
import "./front.css";

/** The privacy page and the terms: a short answer first, then the parts, each
 *  beside its name. The bar only leads home, because someone signed in may be
 *  reading: a demo button here would sign them out of their own workspace. */
export function Legal({
  title,
  short,
  children,
}: {
  title: string;
  short: string;
  children: React.ReactNode;
}) {
  return (
    <div className="front">
      <header className="f-bar" data-past="true">
        <div className="f-wrap">
          <Link className="logo" href="/">
            <Mark />
            Clockwork
          </Link>
        </div>
      </header>
      <main className="f-wrap f-legal">
        <header>
          <h1 className="f-h1">{title}</h1>
          <p>{short}</p>
        </header>
        {children}
      </main>
      <footer className="f-foot f-foot-short">
        <div className="f-wrap">
          <p>Changed {LEGAL_DATE}</p>
          <nav aria-label="Foot">
            <Link href="/">Front page</Link>
            <Link href="/privacy">Privacy</Link>
            <Link href="/terms">Terms</Link>
          </nav>
        </div>
      </footer>
    </div>
  );
}

export function Clause({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h2>{title}</h2>
      <div>{children}</div>
    </section>
  );
}

export function Contact() {
  return <a href={`mailto:${OPERATOR.email}`}>{OPERATOR.email}</a>;
}
