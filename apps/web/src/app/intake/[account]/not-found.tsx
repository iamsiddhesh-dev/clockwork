import { DeadLink } from "@/components/door/dead-link";

export const metadata = { title: "Page not found" };

export default function NotFound() {
  return <DeadLink ask="Check it against the one you were given, or ask for it again." />;
}
