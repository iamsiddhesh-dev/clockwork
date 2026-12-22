import ReactMarkdown from "react-markdown";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";

/**
 * Markdown in a drafted or sent message, drawn as the email draws it
 * (apps/agent/src/clockwork/formatting.py).
 *
 * A draft can carry words a stranger wrote, and a person approves what they
 * can see. So: HTML is shown as text, no image is loaded, and a link or an
 * image never hides where it goes -- the address is written out after it.
 * Reference definitions are kept as written, so no line disappears.
 */

type Node = {
  type: string;
  value?: string;
  url?: string;
  alt?: string | null;
  children?: Node[];
  position?: { start: { offset?: number }; end: { offset?: number } };
};

const AS_WRITTEN = ["linkReference", "imageReference", "footnoteReference"];
const AS_WRITTEN_BLOCKS = ["definition", "footnoteDefinition"];

const text = (value: string): Node => ({ type: "text", value });

function textOf(node: Node): string {
  return node.value ?? (node.children ?? []).map(textOf).join("");
}

/** Whether the words of a link already are its address. */
function saysWhere(label: string, url: string): boolean {
  return (
    label === url ||
    `mailto:${label}` === url ||
    (label.startsWith("www.") && `http://${label}` === url)
  );
}

function nothingHidden() {
  return (tree: Node, file: { value: unknown }) => {
    const source = String(file.value);
    const written = (node: Node) =>
      text(source.slice(node.position?.start.offset, node.position?.end.offset));

    const walk = (parent: Node) => {
      parent.children = parent.children?.flatMap((child) => {
        if (AS_WRITTEN.includes(child.type)) return [written(child)];
        if (AS_WRITTEN_BLOCKS.includes(child.type)) {
          return [{ type: "paragraph", children: [written(child)] }];
        }
        if (child.type === "image") {
          return [text(child.alt ? `${child.alt} (${child.url})` : (child.url ?? ""))];
        }
        walk(child);
        if (child.type === "link" && !saysWhere(textOf(child), child.url ?? "")) {
          return [child, text(` (${child.url})`)];
        }
        return [child];
      });
    };
    walk(tree);
  };
}

export function RichText({ text: source }: { text: string }) {
  return (
    <div className="cw-md">
      <ReactMarkdown
        // A single ~ stays a tilde: "~5 days, ~800" is not struck through.
        remarkPlugins={[[remarkGfm, { singleTilde: false }], remarkBreaks, nothingHidden]}
        components={{
          a: ({ href, children }) =>
            href ? (
              <a href={href} target="_blank" rel="noreferrer">
                {children}
              </a>
            ) : (
              <span>{children}</span>
            ),
          img: () => null,
        }}
      >
        {source}
      </ReactMarkdown>
    </div>
  );
}
