"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { useToasts } from "@/components/shell/toasts";
import { accessToken } from "@/lib/account";
import { api, type Suppression } from "@/lib/api";
import { shortDay } from "@/lib/when";
import { Entry, Section } from "./section";

/** Who is not to get email, by the link in a letter or added here. */
export function StopsSection({ people }: { people: Suppression[] | null }) {
  const router = useRouter();
  const { show, hide } = useToasts();
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function change(act: (token: string) => Promise<unknown>): Promise<boolean> {
    setBusy(true);
    setError(null);
    try {
      await act(await accessToken());
      router.refresh();
      return true;
    } catch (err) {
      setError((err as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function remove(person: Suppression) {
    if (!(await change((token) => api.removeSuppression(token, person.id)))) return;
    show({
      id: "stop",
      mark: "next",
      text: `${person.email} can be emailed again`,
      ms: 7000,
      undo: () => {
        hide("stop");
        void change((token) => api.addSuppression(token, person.email, person.reason));
      },
    });
  }

  return (
    <Section
      id="stops"
      title="Don’t email"
      about="People who asked you to stop, and anyone you add. Nothing can be approved to them."
    >
      {!people ? (
        <p className="set-say bad">Couldn&rsquo;t read the list.</p>
      ) : people.length === 0 ? (
        <p className="set-say">Nobody is on the list.</p>
      ) : (
        people.map((person) => (
          <Entry
            key={person.id}
            mark="next"
            note={
              person.reason === "opt_out" ? (
                // The server's day and the reader's can differ by one.
                <span suppressHydrationWarning>Opted out, {shortDay(new Date(person.created_at))}</span>
              ) : (
                "Added by you"
              )
            }
            action={
              <button
                type="button"
                className="btn"
                disabled={busy}
                aria-label={`Remove ${person.email}`}
                onClick={() => void remove(person)}
              >
                Remove
              </button>
            }
          >
            {person.email}
          </Entry>
        ))
      )}
      <form
        className="add-row"
        onSubmit={async (event) => {
          event.preventDefault();
          if (await change((token) => api.addSuppression(token, email))) setEmail("");
        }}
      >
        <input
          className="input"
          type="email"
          required
          aria-label="Email address not to write to"
          placeholder="client@company.com"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <button className="btn" disabled={busy || !email.trim()}>
          Add
        </button>
      </form>
      {error && <p className="set-say bad">{error}</p>}
    </Section>
  );
}
