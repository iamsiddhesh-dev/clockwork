"use client";

/** A labelled box, on settings and on setting up: what it is called, the box,
 *  and under it what is wrong with it. */

import { useEffect, useId, useState } from "react";
import { currencies, zones } from "@/lib/reference";
import type { Field } from "@/lib/profile";

const LABELS: Record<Field, string> = {
  name: "Name",
  title: "What you do",
  email: "Email",
  timezone: "Time zone",
  currency: "Currency",
  hourly: "Hourly rate",
  min_project_budget: "Smallest project",
  availability_hours: "Hours a week",
  years_experience: "Years working",
  skills: "Skills, with commas between",
  github: "GitHub",
  website: "Portfolio",
};

const OPTIONAL: Field[] = ["min_project_budget", "availability_hours", "years_experience"];
const NUMBERS: Field[] = ["hourly", "min_project_budget", "availability_hours", "years_experience"];
const AUTOCOMPLETE: Partial<Record<Field, string>> = { name: "name", email: "email" };

export type BoxProps = {
  field: Field;
  value: string;
  currency?: string;
  wide?: boolean;
  optional?: boolean;
  placeholder?: string;
  wrong?: string | null;
  onType: (value: string) => void;
  /** A picker's choice, or the box being left. */
  onDone?: (value: string) => void;
  onRetry?: () => void;
  autoFocus?: boolean;
};

export function Box({
  field,
  value,
  currency,
  wide,
  optional = OPTIONAL.includes(field),
  placeholder,
  wrong,
  onType,
  onDone,
  onRetry,
  autoFocus,
}: BoxProps) {
  const id = useId();
  const money = field === "hourly" || field === "min_project_budget";
  const about = wrong ? { "aria-invalid": true, "aria-describedby": `${id}-wrong` } : {};

  return (
    <div className={wide ? "box wide" : "box"}>
      <label htmlFor={id}>
        {LABELS[field]}
        {money && currency ? `, ${currency}` : ""}
        {optional && <small> optional</small>}
      </label>
      {field === "currency" || field === "timezone" ? (
        <Picker id={id} field={field} value={value} onPick={(next) => (onDone ?? onType)(next)} {...about} />
      ) : (
        <input
          id={id}
          name={field}
          className="input"
          type={field === "email" ? "email" : "text"}
          inputMode={NUMBERS.includes(field) ? "numeric" : undefined}
          autoComplete={AUTOCOMPLETE[field] ?? "off"}
          placeholder={placeholder}
          value={value}
          autoFocus={autoFocus}
          onChange={(event) => onType(event.target.value)}
          onBlur={(event) => onDone?.(event.target.value)}
          {...about}
        />
      )}
      {wrong && (
        <p className="box-wrong" id={`${id}-wrong`}>
          {wrong}
          {onRetry && (
            <button type="button" onClick={onRetry}>
              Try again
            </button>
          )}
        </p>
      )}
    </div>
  );
}

function Picker({
  id,
  field,
  value,
  onPick,
  ...about
}: {
  id: string;
  field: "currency" | "timezone";
  value: string;
  onPick: (value: string) => void;
}) {
  // Filled in the browser: the server's list is not the browser's.
  const [choices, setChoices] = useState<string[] | null>(null);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setChoices(field === "currency" ? currencies(value) : zones(value));
    // The saved value is in the list from the start, and stays.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [field]);

  return (
    <select id={id} name={field} className="input" value={value} onChange={(e) => onPick(e.target.value)} {...about}>
      {!value && <option value="">Pick one</option>}
      {(choices ?? (value ? [value] : [])).map((choice) => (
        <option key={choice} value={choice}>
          {choice.replaceAll("_", " ")}
        </option>
      ))}
    </select>
  );
}
