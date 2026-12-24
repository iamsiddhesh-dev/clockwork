import { Door } from "./door";

/** What a client sees when a link sent to them leads nowhere. No way into the
 *  app from here: it is not theirs. */
export function DeadLink({ ask }: { ask: string }) {
  return (
    <Door branded>
      <h1 className="title">This link doesn’t lead anywhere</h1>
      <p>{ask}</p>
      <div className="door-ends">
        <span>Made with Clockwork</span>
      </div>
    </Door>
  );
}
