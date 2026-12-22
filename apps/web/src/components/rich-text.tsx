import type { ReactNode } from "react";

/** The two marks a draft may carry, as the email draws them
 *  (apps/agent/src/clockwork/formatting.py). Everything else is shown as
 *  written; the container keeps the line breaks. */
const MARKS = /`([^`\n]+)`|(?<![\w*])\*\*(?=\S)(.+?)(?<=\S)\*\*(?![\w*])/g;

function parse(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  let at = 0;
  for (const found of text.matchAll(MARKS)) {
    out.push(text.slice(at, found.index));
    const [whole, code, bold] = found;
    out.push(
      code !== undefined ? (
        <code
          key={found.index}
          className="cw-mono"
          style={{
            fontSize: "0.92em",
            padding: "1px 5px",
            borderRadius: 6,
            border: "1px solid var(--rim)",
            background: "var(--glass)",
          }}
        >
          {code}
        </code>
      ) : (
        <strong key={found.index} style={{ fontWeight: 600, color: "var(--ink)" }}>
          {parse(bold)}
        </strong>
      ),
    );
    at = found.index + whole.length;
  }
  out.push(text.slice(at));
  return out;
}

export function RichText({ text }: { text: string }) {
  return <>{parse(text)}</>;
}
