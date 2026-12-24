"use client";

/**
 * A profile that saves by itself, one box at a time, with undo (docs/adr/0023).
 *
 * Three things are kept for each box: what it holds, what was last sent, and
 * what the server last answered with. Saves go one at a time in the order they
 * were made, so an older one can never land on a newer one, and they outlive
 * the page: leaving it neither stops a save nor drops what was typed.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useShell } from "@/components/shell/shell-context";
import { useToasts } from "@/components/shell/toasts";
import { accessToken } from "./account";
import { api, type PortfolioItem, type Profile, type ProfilePatch } from "./api";
import { patchOf, problem, skillList, valuesOf, type Field, type Found, type Values } from "./profile";

let queue: Promise<unknown> = Promise.resolve();
let unanswered = 0;
/** Whether this tab has saved anything: a page it had rendered may be older. */
let everSaved = false;

function send(patch: ProfilePatch): Promise<Profile> {
  unanswered += 1;
  const answer = queue.then(async () => api.patchProfile(await accessToken(), patch));
  queue = answer
    .then(
      () => {
        everSaved = true;
      },
      () => {},
    )
    .finally(() => {
      unanswered -= 1;
    });
  return answer;
}

/** Resolves once every save so far has been answered. */
export const saved = () => queue;

/** A pause this long in typing saves. */
const PAUSE_MS = 900;

const trimmed = (values: Values) =>
  Object.fromEntries(Object.entries(values).map(([field, text]) => [field, text.trim()])) as Values;

export type Wrong = { why: string; failed: boolean };

export function useProfileFields(initial: Profile | null) {
  const { show, hide } = useToasts();
  const { refreshSummary } = useShell();
  const [values, setValues] = useState(() => trimmed(valuesOf(initial)));
  const [wrong, setWrong] = useState<Partial<Record<Field, Wrong>>>({});
  const [profile, setProfile] = useState(initial);
  const typed = useRef(values);
  const sent = useRef(values);
  const stored = useRef(values);
  const latest = useRef(initial);
  const timers = useRef(new Map<Field, number>());

  const put = useCallback((field: Field, value: string) => {
    typed.current = { ...typed.current, [field]: value };
    setValues(typed.current);
  }, []);

  const answered = useCallback((answer: Profile) => {
    latest.current = answer;
    setProfile(answer);
  }, []);

  const mark = useCallback((field: Field, why?: Wrong) => {
    setWrong((all) => {
      if (!why && !all[field]) return all;
      const next = { ...all };
      if (why) next[field] = why;
      else delete next[field];
      return next;
    });
  }, []);

  /** Save a box if it holds something new. `quiet` is a pause while typing:
   *  what is wrong with a half-typed value is not said yet. */
  const save = useCallback(
    function save(field: Field, { quiet = false, undoing = false } = {}) {
      window.clearTimeout(timers.current.get(field));
      const value = typed.current[field].trim();
      const why = problem(field, typed.current);
      if (why) {
        if (quiet || value === sent.current[field]) return;
        mark(field, { why, failed: false });
        show({ id: "profile-wrong", mark: "bad", text: why, ms: 4000 });
        return;
      }
      mark(field);
      if (value === sent.current[field]) return;
      sent.current = { ...sent.current, [field]: value };

      send(patchOf(field, value)).then(
        (answer) => {
          answered(answer);
          if (field === "name" || field === "title") refreshSummary();
          const before = stored.current[field];
          stored.current = { ...stored.current, [field]: value };
          const canUndo = !undoing && !problem(field, { ...stored.current, [field]: before });
          show({
            id: "profile",
            mark: "done",
            text: undoing ? "Put back" : "Saved",
            ms: canUndo ? 5000 : 2500,
            undo: canUndo
              ? () => {
                  // Typed over since: that is the newer wish.
                  if (sent.current[field] !== value) return;
                  hide("profile");
                  put(field, before);
                  save(field, { undoing: true });
                }
              : undefined,
          });
        },
        (error: Error) => {
          // A later save of this box is on its way and will say how it went.
          if (sent.current[field] !== value) return;
          sent.current = { ...sent.current, [field]: stored.current[field] };
          mark(field, { why: `Not saved. ${error.message}`, failed: true });
          show({ id: "profile-wrong", mark: "bad", text: `Not saved. ${error.message}`, ms: 6000 });
        },
      );

      // One link is enough, so filling one can make the other fine to empty.
      const other = field === "github" ? "website" : field === "website" ? "github" : null;
      if (other && !problem(other, typed.current)) save(other, { quiet: true });
    },
    [answered, hide, mark, put, refreshSummary, show],
  );

  const type = useCallback(
    (field: Field, value: string) => {
      put(field, value);
      mark(field);
      window.clearTimeout(timers.current.get(field));
      timers.current.set(field, window.setTimeout(() => save(field, { quiet: true }), PAUSE_MS));
    },
    [mark, put, save],
  );

  const pick = useCallback(
    (field: Field, value: string) => {
      put(field, value);
      save(field);
    },
    [put, save],
  );

  /** What was read from the person's links, saved in one go. */
  const keep = useCallback(
    function keep(found: Found, undoing = false) {
      const before: Found = {
        title: stored.current.title,
        skills: stored.current.skills,
        positioning: latest.current?.positioning ?? null,
        portfolio: (latest.current?.portfolio ?? []) as PortfolioItem[],
      };
      const texts = { title: found.title.trim(), skills: skillList(found.skills).join(", ") };
      for (const field of ["title", "skills"] as const) {
        window.clearTimeout(timers.current.get(field));
        put(field, texts[field]);
        mark(field);
      }
      sent.current = { ...sent.current, ...texts };

      send({
        title: texts.title || null,
        skills: skillList(texts.skills),
        positioning: found.positioning,
        portfolio: found.portfolio,
      }).then(
        (answer) => {
          answered(answer);
          stored.current = { ...stored.current, ...texts };
          show({
            id: "profile",
            mark: "done",
            text: undoing ? "Put back" : "Saved what was read",
            ms: undoing ? 2500 : 8000,
            undo: undoing
              ? undefined
              : () => {
                  hide("profile");
                  keep(
                    {
                      ...before,
                      // Not the boxes typed over since.
                      title: sent.current.title === texts.title ? before.title : sent.current.title,
                      skills: sent.current.skills === texts.skills ? before.skills : sent.current.skills,
                    },
                    true,
                  );
                },
          });
        },
        (error: Error) => {
          sent.current = { ...sent.current, title: stored.current.title, skills: stored.current.skills };
          show({ id: "profile-wrong", mark: "bad", text: `Not saved. ${error.message}`, ms: 6000 });
        },
      );
    },
    [answered, hide, mark, put, show],
  );

  /** The boxes as they are now, for work that finishes later. */
  const current = useCallback(() => ({ values: typed.current, profile: latest.current }), []);

  // Leaving the page saves what is still waiting for a pause.
  useEffect(
    () => () => {
      for (const field of Object.keys(typed.current) as Field[]) {
        if (typed.current[field].trim() !== sent.current[field]) save(field);
      }
    },
    [save],
  );

  // Closing the tab cannot wait for that, so the browser asks first.
  useEffect(() => {
    const ask = (event: BeforeUnloadEvent) => {
      const waiting = (Object.keys(typed.current) as Field[]).some(
        (field) => typed.current[field].trim() !== stored.current[field],
      );
      if (waiting || unanswered) event.preventDefault();
    };
    window.addEventListener("beforeunload", ask);
    return () => window.removeEventListener("beforeunload", ask);
  }, []);

  // A page come back to can be older than what was saved from it: read again,
  // and take what has not been touched since.
  useEffect(() => {
    if (!everSaved && !unanswered) return;
    let left = false;
    void (async () => {
      await saved();
      const fresh = await api.getProfile(await accessToken()).catch(() => null);
      if (left || !fresh) return;
      const now = trimmed(valuesOf(fresh));
      for (const field of Object.keys(now) as Field[]) {
        if (typed.current[field].trim() !== sent.current[field]) continue;
        typed.current = { ...typed.current, [field]: now[field] };
        sent.current = { ...sent.current, [field]: now[field] };
        stored.current = { ...stored.current, [field]: now[field] };
      }
      setValues(typed.current);
      answered(fresh);
    })();
    return () => {
      left = true;
    };
  }, [answered]);

  return { values, wrong, profile, type, pick, save, keep, current };
}
