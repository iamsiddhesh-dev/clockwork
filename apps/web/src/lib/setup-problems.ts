/**
 * What went wrong while setting up, for the first look at Today: the leads
 * that couldn't be scored, a job board that didn't answer.
 *
 * In sessionStorage rather than the address: it is about this one visit.
 */

const KEY = "cw-setup-problems";

export function saveSetupProblems(problems: string[]) {
  try {
    window.sessionStorage.setItem(KEY, problems.join(" "));
  } catch {
    /* private window: they just won't be shown */
  }
}

export function readSetupProblems(): string {
  try {
    return window.sessionStorage.getItem(KEY) ?? "";
  } catch {
    return "";
  }
}
