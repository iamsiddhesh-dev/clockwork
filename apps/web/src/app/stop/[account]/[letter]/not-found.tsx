import { DeadLink } from "@/components/door/dead-link";

export const metadata = { title: "Page not found" };

export default function NotFound() {
  return <DeadLink ask="Open it from the email again, or reply to that email and ask to be left alone." />;
}
