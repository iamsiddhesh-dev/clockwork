/** A profile as it sits in text boxes: what each box holds, what is wrong with
 *  it, and what saving it sends. */

import { api, type ImportedProfileResult, type PortfolioItem, type Profile, type ProfilePatch } from "./api";
import { followResult } from "./follow-run";
import { runErrorText } from "./humanize";

export type Field =
  | "name"
  | "title"
  | "email"
  | "timezone"
  | "currency"
  | "hourly"
  | "min_project_budget"
  | "availability_hours"
  | "years_experience"
  | "skills"
  | "github"
  | "website";

export type Values = Record<Field, string>;

/** Past this, scoring gets no sharper. */
const MAX_SKILLS = 20;

export function skillList(text: string): string[] {
  const seen = new Set<string>();
  return text
    .split(",")
    .map((skill) => skill.trim())
    .filter((skill) => {
      const key = skill.toLowerCase();
      if (!key || seen.has(key)) return false;
      seen.add(key);
      return true;
    })
    .slice(0, MAX_SKILLS);
}

const grouped = (n: number | null | undefined) =>
  n === null || n === undefined ? "" : Number(n).toLocaleString("en-US");

export function valuesOf(profile: Profile | null): Values {
  const links = profile?.links ?? {};
  return {
    name: profile?.name ?? "",
    title: profile?.title ?? "",
    email: profile?.email ?? "",
    timezone: profile?.timezone ?? "",
    currency: profile?.rates?.currency ?? "USD",
    hourly: grouped(profile?.rates?.hourly),
    min_project_budget: grouped(profile?.min_project_budget),
    availability_hours: grouped(profile?.availability_hours),
    years_experience: grouped(profile?.years_experience),
    skills: (profile?.skills ?? []).join(", "),
    github: links.github ?? "",
    website: links.website ?? "",
  };
}

/** A GitHub handle, or any github.com link: the importer takes the first path
 *  segment either way. */
const GITHUB = /^(@?[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?|(https?:\/\/)?(www\.)?github\.com\/\S+)$/i;
/** Something with a dot and no spaces. Loose: portfolios live on every kind of
 *  domain, and the importer reports what it managed to read. */
const WEBSITE = /^(https?:\/\/)?[^\s/.]+\.[^\s]+$/i;
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
/** 95, 3,000 or 42.50 */
const NUMBER = /^(\d{1,3}(,\d{3})+|\d+)(\.\d+)?$/;

const numberOf = (text: string) => Number(text.replace(/,/g, ""));

function whole(text: string, low: number, high: number): boolean {
  if (!NUMBER.test(text)) return false;
  const n = numberOf(text);
  return Number.isInteger(n) && n >= low && n <= high;
}

/** Why a box cannot be saved as it is, or null. The two links are judged
 *  together, because one of them is enough. */
export function problem(field: Field, values: Values): string | null {
  const text = values[field].trim();
  switch (field) {
    case "name":
      return text ? null : "Your name can’t be empty";
    case "title":
      return text ? null : "Say what you do, in a few words";
    case "email":
      return EMAIL.test(text) ? null : "That email doesn’t look right";
    case "timezone":
    case "currency":
      return text ? null : "Pick one";
    case "hourly":
      return NUMBER.test(text) && numberOf(text) > 0 ? null : "Use a number, like 95";
    case "min_project_budget":
      return !text || NUMBER.test(text) ? null : "Use a number, like 3,000";
    case "availability_hours":
      return !text || whole(text, 1, 168) ? null : "Use whole hours, from 1 to 168";
    case "years_experience":
      return !text || whole(text, 0, 60) ? null : "Use whole years, from 0 to 60";
    case "skills":
      return skillList(text).length ? null : "Add at least one skill";
    case "github":
    case "website": {
      if (!values.github.trim() && !values.website.trim()) return "Keep a GitHub or a portfolio link";
      if (!text) return null;
      if (field === "github") return GITHUB.test(text) ? null : "That GitHub link doesn’t look right";
      return WEBSITE.test(text) ? null : "That portfolio link doesn’t look right";
    }
  }
}

/** What saving one box sends: that field and no other. */
export function patchOf(field: Field, value: string): ProfilePatch {
  const text = value.trim();
  const optional = text ? numberOf(text) : null;
  switch (field) {
    case "name":
      return { name: text };
    case "title":
      return { title: text || null };
    case "email":
      return { email: text || null };
    case "timezone":
      return { timezone: text || null };
    case "currency":
      return { rates: { currency: text } };
    case "hourly":
      return { rates: { hourly: numberOf(text) } };
    case "min_project_budget":
      return { min_project_budget: optional };
    case "availability_hours":
      return { availability_hours: optional };
    case "years_experience":
      return { years_experience: optional };
    case "skills":
      return { skills: skillList(text) };
    case "github":
      return { links: { github: text } };
    case "website":
      return { links: { website: text } };
  }
}

/** A whole profile from the boxes, over what was there already. */
export function profileOf(values: Values, before: Profile | null): Omit<Profile, "id" | "user_id"> {
  const number = (text: string) => (text.trim() ? numberOf(text.trim()) : null);
  return {
    voice_samples: before?.voice_samples ?? [],
    portfolio: before?.portfolio ?? [],
    positioning: before?.positioning ?? null,
    payment_terms: before?.payment_terms ?? "Payment due 14 days after invoice",
    name: values.name.trim(),
    title: values.title.trim() || null,
    email: values.email.trim() || null,
    timezone: values.timezone || null,
    skills: skillList(values.skills),
    rates: { ...before?.rates, currency: values.currency, hourly: number(values.hourly) ?? undefined },
    min_project_budget: number(values.min_project_budget),
    availability_hours: number(values.availability_hours),
    years_experience: number(values.years_experience),
    links: { ...before?.links, github: values.github.trim(), website: values.website.trim() },
  };
}

/** What reading someone's work changes. */
export type Found = { title: string; skills: string; positioning: string | null; portfolio: PortfolioItem[] };

/** How long to wait for the links to be read. */
const READ_WAIT_MS = 120_000;

/** Read the person's GitHub and portfolio. Never throws: a board that can't be
 *  read or a model that's rate-limited should not stop anyone, so a failure
 *  comes back as a sentence. */
export async function readLinks(
  account: string,
  links: { github: string; website: string },
  signal?: AbortSignal,
): Promise<{ read: ImportedProfileResult["profile"]; note: string; pages?: number }> {
  const github = links.github.trim() || null;
  const website = links.website.trim() || null;
  if (!github && !website) return { read: null, note: "Add a link first." };
  try {
    const { run_id } = await api.importProfile(account, { github, website });
    const { run, result } = await followResult<ImportedProfileResult>(run_id, {
      signal,
      giveUpAfterMs: READ_WAIT_MS,
    });
    if (run.status === "failed") {
      return { read: null, note: `Couldn’t read your links. ${runErrorText(run.error)}` };
    }
    // Asking again while it runs follows the same read.
    if (!result) return { read: null, note: "Still reading your links. Try again in a moment." };
    if (!result.read.length) {
      return { read: null, note: result.skipped[0] ?? "Couldn’t read those links." };
    }
    const found = result.profile?.highlights.filter((h) => h.summary.trim()).length ?? 0;
    const asIs =
      result.summarised === false
        ? " No model had room to summarise them, so these are your repositories as they are."
        : "";
    return {
      read: result.profile,
      pages: result.read.length,
      note: `Read ${result.read.join(" and ")}${found ? `, ${found} result${found === 1 ? "" : "s"} found` : ""}.${asIs}`,
    };
  } catch (err) {
    return { read: null, note: `Couldn’t read your links: ${(err as Error).message}` };
  }
}

/** Fold what was read into what is there now. What the person chose wins:
 *  their title stays and their skills come first. The summary and past results
 *  are only ever read, so a fresh read replaces them. */
export function merged(
  now: { title: string; skills: string; positioning: string | null; portfolio: PortfolioItem[] },
  read: NonNullable<ImportedProfileResult["profile"]>,
): Found {
  const highlights = read.highlights.filter((h) => h.summary.trim());
  return {
    title: now.title.trim() ? now.title : (read.title ?? ""),
    skills: skillList([now.skills, ...read.skills].join(",")).join(", "),
    positioning: read.headline?.trim() || now.positioning,
    portfolio: highlights.length ? highlights : now.portfolio,
  };
}
