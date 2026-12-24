import type { Summary } from "@/lib/api";

export type PageKey =
  | "today"
  | "approvals"
  | "clients"
  | "leads"
  | "money"
  | "activity"
  | "settings";

export type NavPage = {
  key: PageKey;
  href: string;
  label: string;
  /** A little space above it. */
  apart?: boolean;
};

export const PAGES: NavPage[] = [
  { key: "today", href: "/today", label: "Today" },
  { key: "approvals", href: "/approvals", label: "Approvals" },
  { key: "clients", href: "/clients", label: "Clients" },
  { key: "leads", href: "/leads", label: "Leads" },
  { key: "money", href: "/money", label: "Money" },
  { key: "activity", href: "/activity", label: "Activity", apart: true },
  { key: "settings", href: "/settings", label: "Settings" },
];

const ROW = 42;
const APART = 20;

/** Where the block behind the current page sits: `at` is its place in PAGES. */
export function slabTop(at: number): number {
  return at * ROW + (PAGES.slice(0, at + 1).some((page) => page.apart) ? APART : 0);
}

function under(pathname: string, href: string): boolean {
  return pathname === href || pathname.startsWith(`${href}/`);
}

/** The page an address belongs to: one client is still Clients. */
export function pageAt(pathname: string): NavPage | null {
  return PAGES.find((page) => under(pathname, page.href)) ?? null;
}

/** What is waiting on a page. Only letters to approve are the
 *  freelancer's move, so only they get the orange. */
export function countOf(page: PageKey, summary: Summary | null): number {
  if (!summary) return 0;
  if (page === "approvals") return summary.pending_approvals;
  if (page === "clients") return summary.unread;
  if (page === "money") return summary.late;
  if (page === "activity") return summary.failed;
  return 0;
}
