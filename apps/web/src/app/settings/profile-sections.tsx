"use client";

import { useState } from "react";
import { Box } from "@/components/box";
import { accessToken } from "@/lib/account";
import type { Profile } from "@/lib/api";
import { merged, problem, readLinks, type Field } from "@/lib/profile";
import { useProfileFields } from "@/lib/profile-save";
import { useWork } from "@/lib/use-work";
import { howMany } from "@/lib/words";
import { Section } from "./section";

export function ProfileSections({ initial }: { initial: Profile | null }) {
  const form = useProfileFields(initial);
  const [note, setNote] = useState<string | null>(null);
  const { working, track } = useWork(setNote);
  const reading = "read" in working;

  const box = (field: Field, more: { wide?: boolean; placeholder?: string } = {}) => (
    <Box
      field={field}
      value={form.values[field]}
      currency={form.values.currency}
      wrong={form.wrong[field]?.why}
      onType={(value) => form.type(field, value)}
      onDone={field === "currency" || field === "timezone" ? (v) => form.pick(field, v) : () => form.save(field)}
      onRetry={form.wrong[field]?.failed ? () => form.save(field) : undefined}
      {...more}
    />
  );

  function read() {
    setNote(null);
    form.save("github");
    form.save("website");
    return track("read", "Reading", async ({ signal }) => {
      const { values } = form.current();
      const found = await readLinks(await accessToken(), values, signal);
      if (signal?.aborted) return;
      setNote(found.note);
      if (!found.read) return;
      // Onto the boxes as they are now: they may have changed while it read.
      const now = form.current();
      form.keep(
        merged(
          {
            title: now.values.title,
            skills: now.values.skills,
            positioning: now.profile?.positioning ?? null,
            portfolio: now.profile?.portfolio ?? [],
          },
          found.read,
        ),
      );
    });
  }

  const results = form.profile?.portfolio?.length ?? 0;
  const links = problem("github", form.values) ?? problem("website", form.values);

  return (
    <>
      <Section id="profile" title="Profile" about="Used to score leads, price quotes and sign letters.">
        <div className="fields">
          {box("name")}
          {box("title")}
          {box("email")}
          {box("timezone")}
          {box("currency")}
          {box("hourly")}
          {box("min_project_budget")}
          {box("availability_hours")}
          {box("years_experience")}
          {box("skills", { wide: true, placeholder: "Python, PostgreSQL, Stripe" })}
        </div>
      </Section>

      <Section id="work" title="Your work" about="Read to judge which leads fit you, and quoted in pitches.">
        <div className="fields">
          {box("github", { placeholder: "github.com/you" })}
          {box("website", { placeholder: "yoursite.dev" })}
        </div>
        <div className="set-act">
          <button type="button" className="btn" disabled={reading || Boolean(links)} onClick={() => void read()}>
            {reading ? "Reading your work" : "Read my work again"}
          </button>
          <p role="status">
            {reading ? "" : (note ?? (results ? `${howMany(results, "result")} to quote from.` : "Nothing read yet."))}
          </p>
        </div>
      </Section>
    </>
  );
}
