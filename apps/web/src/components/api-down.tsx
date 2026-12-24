import { ApiDownRetry } from "./api-down-retry";

/**
 * Shown when a page could not reach the agent API.
 *
 * Catching a failed read into an empty list would draw "nothing yet" over a
 * workspace full of things. An empty page is a claim about the data; it is
 * only made when the data was read.
 */
export function ApiDown({ what }: { what: string }) {
  return (
    <div className="empty">
      <h2>{what} is taking a moment to load</h2>
      <p>Your data is safe. The agent is waking up, which usually takes a few seconds.</p>
      <ApiDownRetry />
    </div>
  );
}
