/** The words of a sample letter, as the app sets them: a paragraph each, a list
 *  for an array, and **the figure** in bold. */
export function Words({ text }: { text: (string | string[])[] }) {
  return (
    <div className="cw-md">
      {text.map((part, i) =>
        typeof part === "string" ? (
          <p key={i}>{part.split("**").map((bit, j) => (j % 2 ? <strong key={j}>{bit}</strong> : bit))}</p>
        ) : (
          <ul key={i}>
            {part.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        ),
      )}
    </div>
  );
}
