import Link from "next/link";
import { PARTS } from "./parts";
import { Name } from "./name";
import { TryDemo } from "./try-demo";

const REPO = "https://github.com/iamsiddhesh-dev/clockwork";
const PROJECT = [
  { href: REPO, label: "Source code" },
  { href: `${REPO}/tree/main/docs/adr`, label: "Design decisions" },
  { href: `${REPO}/blob/main/docs/capacity.md`, label: "What it can hold" },
];

export function Foot() {
  return (
    <footer className="f-foot">
      <div className="f-wrap">
        <div className="f-columns">
          <p>The business side of freelancing, run on your yes.</p>
          <div>
            <h2>Product</h2>
            <ul>
              <li>
                <TryDemo plain />
              </li>
              <li>
                <Link href="/signin">Sign in</Link>
              </li>
            </ul>
          </div>
          <div>
            <h2>This page</h2>
            <ul>
              {PARTS.map(({ href, label }) => (
                <li key={href}>
                  <a href={href}>{label}</a>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <h2>Project</h2>
            <ul>
              {PROJECT.map(({ href, label }) => (
                <li key={href}>
                  <a href={href}>{label}</a>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <h2>Legal</h2>
            <ul>
              <li>
                <Link href="/privacy">Privacy</Link>
              </li>
              <li>
                <Link href="/terms">Terms</Link>
              </li>
            </ul>
          </div>
        </div>
        <Name />
      </div>
    </footer>
  );
}
