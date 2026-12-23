// Runs before the app becomes interactive (Next's instrumentation-client).
import { report } from "@/lib/report";

window.addEventListener("error", (event) => {
  // Null for a script from another origin, which says nothing to act on.
  if (event.error) report(event.error);
});
window.addEventListener("unhandledrejection", (event) => report(event.reason));
