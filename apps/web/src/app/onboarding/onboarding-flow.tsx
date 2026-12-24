"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Box } from "@/components/box";
import { Door } from "@/components/door/door";
import { accessToken } from "@/lib/account";
import {
  api,
  type Accepted,
  type LinkCheckReport,
  type Profile,
  type ScoreReport,
  type SyncReport,
} from "@/lib/api";
import { followResult } from "@/lib/follow-run";
import { merged, problem, profileOf, readLinks, valuesOf, type Field, type Values } from "@/lib/profile";
import { guessTimeZone } from "@/lib/reference";
import { saveSetupProblems } from "@/lib/setup-problems";

type Step = { title: string; about: string; fields: Field[]; wide: Field[] };

const STEPS: Step[] = [
  {
    title: "Who are you?",
    about: "This is how letters are signed.",
    fields: ["name", "title"],
    wide: ["name", "title"],
  },
  {
    title: "What do you do?",
    about: "Leads are scored against this, and quotes priced from it.",
    fields: ["skills", "currency", "hourly", "availability_hours", "min_project_budget", "years_experience"],
    wide: ["skills"],
  },
  {
    title: "Where’s your work?",
    about: "Read once, to judge which leads fit you. One link is enough.",
    fields: ["github", "website"],
    wide: ["github", "website"],
  },
];

const PLACEHOLDERS: Partial<Record<Field, string>> = {
  name: "Maya Okonkwo",
  title: "Backend engineer, payments and billing",
  skills: "Python, PostgreSQL, Stripe",
  hourly: "95",
  github: "github.com/you",
  website: "yoursite.dev",
};

const PHASES = [
  "Saving your profile",
  "Reading your GitHub and portfolio",
  "Finding leads on three job boards",
  "Checking each posting is still open",
  "Scoring leads against your work",
];

/** Leads scored during setup. Each score is a model call on a shared budget, so
 *  setup scores a first batch and the Leads page does the rest. */
const SETUP_SCORE_BATCH = 6;
/** The longest one stage of setup is waited for before moving on. */
const SETUP_WAIT_MS = 180_000;

/** What a finished stage found, and whether it did what it set out to. */
type Outcome = { said: string; ok: boolean };

export function OnboardingFlow({ initial, email }: { initial: Profile | null; email: string | null }) {
  const router = useRouter();
  const [values, setValues] = useState<Values>(() => valuesOf(initial));
  const [wrong, setWrong] = useState<Partial<Record<Field, string>>>({});
  const [step, setStep] = useState(0);
  const [outcomes, setOutcomes] = useState<Outcome[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { title, about, fields, wide } = STEPS[step];

  // Stops following if the page is left. The work goes on without it.
  const leaving = useRef<AbortController | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    leaving.current = controller;
    return () => controller.abort();
  }, []);

  function set(field: Field, value: string) {
    setValues((now) => ({ ...now, [field]: value }));
    setWrong((all) => ({ ...all, [field]: undefined }));
  }

  function next(event: React.FormEvent) {
    event.preventDefault();
    const found = Object.fromEntries(fields.map((field) => [field, problem(field, values) ?? undefined]));
    setWrong(found);
    if (Object.values(found).some(Boolean)) return;
    if (step < STEPS.length - 1) setStep(step + 1);
    else void run();
  }

  async function run() {
    setError(null);
    setOutcomes([]);
    const signal = leaving.current?.signal;
    const problems: string[] = [];
    const done = (said: string, ok = true) => setOutcomes((all) => [...(all ?? []), { said, ok }]);
    // Not asked for here: the address they signed in with and this browser's
    // zone. Both can be changed in Settings.
    const filled: Values = {
      ...values,
      email: values.email || email || "",
      timezone: values.timezone || guessTimeZone(),
    };
    const profile = profileOf(filled, initial);

    // The profile first and on its own: everything after this can fail without
    // losing what was just typed.
    let account: string;
    try {
      account = await accessToken();
      await api.saveProfile(account, profile);
      done("");
    } catch (err) {
      setError((err as Error).message);
      setOutcomes(null);
      return;
    }

    // Their work. An unreadable link must not stop anyone finishing.
    const read = await readLinks(account, filled, signal);
    if (signal?.aborted) return;
    if (read.read) {
      const found = merged(
        {
          title: filled.title,
          skills: filled.skills,
          positioning: profile.positioning,
          portfolio: profile.portfolio,
        },
        read.read,
      );
      try {
        await api.saveProfile(
          account,
          profileOf(
            { ...filled, title: found.title, skills: found.skills },
            { ...profile, positioning: found.positioning, portfolio: found.portfolio },
          ),
        );
        done(`${read.pages} ${read.pages === 1 ? "link" : "links"} read`);
      } catch {
        problems.push("Couldn't save what was read from your links.");
        done("Not saved", false);
      }
    } else {
      done("Not read", false);
    }

    // Leads. Each stage is best effort: a board that's down or a rate-limited
    // scorer leaves the rest intact, and Today says which part didn't finish.
    async function follow<T>(
      queue: () => Promise<Accepted>,
      failed: string,
      waiting: string,
    ): Promise<T | null> {
      try {
        const { run_id } = await queue();
        const { run, result } = await followResult<T>(run_id, { signal, giveUpAfterMs: SETUP_WAIT_MS });
        if (run.status === "running") problems.push(waiting);
        else if (!result) problems.push(failed);
        return result;
      } catch {
        problems.push(failed);
        return null;
      }
    }

    const sync = await follow<SyncReport>(
      () => api.syncOpportunities(account),
      "The job boards didn't answer. Try Look for more on Leads.",
      "Leads are still coming in. They'll show up on Leads.",
    );
    const fetched = sync?.sources.reduce((total, source) => total + (source.fetched ?? 0), 0);
    done(sync ? `${fetched} found` : "Not finished", Boolean(sync));

    const checked = await follow<LinkCheckReport>(
      () => api.verifyLinks(account, 30),
      "Link checking didn't finish.",
      "Links are still being checked.",
    );
    done(checked ? `${checked.closed + checked.gone} closed` : "Not finished", Boolean(checked));

    const scoring = await follow<ScoreReport>(
      () => api.scoreOpportunities(account, SETUP_SCORE_BATCH),
      "Scoring didn't finish. Try Look for more on Leads.",
      "Leads are still being scored. Scores will show up on Leads.",
    );
    if (scoring && scoring.failed > 0) {
      problems.push(
        `${scoring.failed} lead${scoring.failed === 1 ? "" : "s"} couldn't be scored yet. Try again on Leads.`,
      );
    }
    done(scoring ? `${scoring.scored} scored` : "Not finished", Boolean(scoring));
    if (signal?.aborted) return;

    // Let the last line be seen before moving on.
    await new Promise((resolve) => setTimeout(resolve, 500));
    saveSetupProblems(problems);
    router.push("/today");
    router.refresh();
  }

  return (
    <Door
      wide
      panel={{
        lines: ["Three questions,", "then it starts", "looking."],
        marks: ["You", "Your work", "Proof"],
        at: Math.min(step, 2),
      }}
    >
      {outcomes === null ? (
        <>
          <h1 className="title">{title}</h1>
          <p>{about}</p>
          {error && (
            <p className="set-say bad" role="alert">
              That didn&rsquo;t save. {error}
            </p>
          )}
          <form onSubmit={next} noValidate>
            <div className="fields">
              {fields.map((field) => (
                <Box
                  key={field}
                  field={field}
                  value={values[field]}
                  currency={values.currency}
                  wide={wide.includes(field)}
                  optional={step === 1 ? undefined : false}
                  placeholder={PLACEHOLDERS[field]}
                  wrong={wrong[field]}
                  onType={(value) => set(field, value)}
                  autoFocus={field === fields[0]}
                />
              ))}
            </div>
            <div className="door-actions">
              <button className="btn ink">{step < STEPS.length - 1 ? "Continue" : "Find my first leads"}</button>
              {step > 0 && (
                <button
                  type="button"
                  className="btn quiet"
                  onClick={() => {
                    setWrong({});
                    setStep(step - 1);
                  }}
                >
                  Back
                </button>
              )}
            </div>
          </form>
        </>
      ) : (
        <>
          <h1 className="title">Finding your first leads</h1>
          <p>About a minute and a half. Your profile is saved first.</p>
          <ol className="door-lines" role="status">
            {PHASES.map((phase, i) => {
              const outcome = outcomes[i];
              const mark = outcome ? (outcome.ok ? "done" : "bad") : i === outcomes.length ? "agent" : "next";
              return (
                <li className={mark === "next" ? "entry ahead" : "entry"} key={phase}>
                  <i className={`mark ${mark}`} />
                  <span className="entry-main">{phase}</span>
                  <span className="entry-note">{outcome?.said}</span>
                </li>
              );
            })}
          </ol>
        </>
      )}
    </Door>
  );
}
