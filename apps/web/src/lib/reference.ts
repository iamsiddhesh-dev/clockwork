/** The lists behind the two pickers on a profile. Read from the runtime, not
 *  typed out: a browser knows its own zones and currencies. */

const COMMON_CURRENCIES = ["USD", "EUR", "GBP", "CAD", "AUD", "INR"];

function supported(kind: "timeZone" | "currency"): string[] {
  try {
    return Intl.supportedValuesOf(kind);
  } catch {
    return [];
  }
}

/** Every choice, and the saved one even if the runtime does not list it (an
 *  older spelling of a zone, say). */
function including(all: string[], current: string): string[] {
  return current && !all.includes(current) ? [current, ...all] : all;
}

export function zones(current: string): string[] {
  return including(supported("timeZone"), current);
}

export function currencies(current: string): string[] {
  const rest = supported("currency").filter((code) => !COMMON_CURRENCIES.includes(code));
  return including([...COMMON_CURRENCIES, ...rest], current);
}

export function guessTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "";
  } catch {
    return "";
  }
}
