/**
 * Thin client for the Clockwork agent API (apps/agent).
 *
 * Every call takes the caller's workspace id as its first argument and
 * sends it as `X-Clockwork-Account`. There is no sign-in and no token:
 * the id comes from a cookie set during onboarding (see lib/account.ts),
 * and apps/agent's auth.py resolves it -- and is explicit that this
 * identifies a workspace rather than authenticating a person.
 *
 * The first parameter is still named `account` everywhere rather than
 * being threaded through some context, so it stays obvious at each call
 * site that a request is scoped to one workspace.
 */

// Trailing slash stripped: every path below starts with "/", and a URL
// pasted as "https://clockwork-api.vercel.app/" would otherwise produce
// "//runs", which some hosts answer with a redirect and fetch then follows
// as a GET, turning every POST into a confusing 405.
export const API_URL = (process.env.NEXT_PUBLIC_API_URL?.trim() || "http://localhost:8000").replace(
  /\/+$/,
  "",
);

/**
 * The address to fetch from, wherever this code is running.
 *
 * Pages rendered by the Next server use `API_INTERNAL_URL` when it is set,
 * for a setup where that server cannot reach the API at the browser's
 * address: under docker compose, localhost inside the web container is the
 * web container. It is read at run time and never reaches the browser.
 */
export function apiBase(): string {
  const internal = typeof window === "undefined" ? process.env.API_INTERNAL_URL?.trim() : undefined;
  return internal ? internal.replace(/\/+$/, "") : API_URL;
}

export type Approval = {
  id: string;
  user_id: string;
  run_id: string | null;
  action_type: string;
  risk: "medium" | "high";
  payload: { thread_id?: string; body?: string; [key: string]: unknown };
  rationale: string | null;
  citations: string[];
  state_diff: Record<string, unknown>;
  status: "pending" | "approved" | "rejected" | "executed" | "failed";
  decided_at: string | null;
  executed_at: string | null;
  created_at: string;
};

export type Thread = {
  id: string;
  user_id: string;
  contact_name: string | null;
  contact_email: string | null;
  channel: string;
  status: "open" | "closed";
  last_message_at: string | null;
  created_at: string;
};

export type Message = {
  id: string;
  thread_id: string;
  user_id: string;
  direction: "inbound" | "outbound";
  body: string;
  sent_at: string;
  created_at: string;
};

export type Deal = {
  id: string;
  user_id: string;
  thread_id: string;
  intent: string | null;
  stage: "new" | "qualified" | "quoted" | "won" | "lost";
  score: "hot" | "warm" | "cold" | null;
  score_rationale: string | null;
  estimated_value: number | null;
  source: string | null;
  next_action: string | null;
  next_action_at: string | null;
  created_at: string;
  updated_at: string;
};

export type PortfolioItem = {
  title: string;
  summary: string;
  tags?: string[];
  /** Where this came from -- "GitHub" or "Portfolio" -- and a link to it,
   *  so a score that cites it can be checked by clicking through. */
  source?: string;
  url?: string | null;
};

/** One reason a lead fits, tied to the real piece of work it rests on.
 *  Older scores stored plain sentences, so a card reads both. */
export type EvidenceItem = {
  text: string;
  refs?: string[];
  kind: "work" | "skill";
  source: string;
  title: string;
  url: string | null;
};

export type Profile = {
  id?: string;
  user_id?: string;
  name: string;
  /** The headline under the name, Upwork-style: "Backend engineer ·
   *  payments". Frames every pitch and sharpens fit scoring. */
  title: string | null;
  /** Contact data, not a credential -- nothing signs in with it. */
  email: string | null;
  skills: string[];
  years_experience: number | null;
  rates: { hourly?: number; currency?: string; [key: string]: unknown };
  /** The floor. score_fit marks a posting down when its budget is
   *  clearly under this. */
  min_project_budget: number | null;
  /** Hours a week genuinely available -- what separates a freelancer
   *  from a job applicant, and what catches full-time roles wearing a
   *  contract label. */
  availability_hours: number | null;
  /** Stored as `positioning`; presented as "Overview". */
  positioning: string | null;
  voice_samples: string[];
  portfolio: PortfolioItem[];
  payment_terms: string | null;
  timezone?: string | null;
  /** Where their work lives. Both are read by the importer, which fills
   *  `positioning` and `portfolio` from them -- neither is typed by hand. */
  links?: {
    website?: string;
    github?: string;
  };
};

export type ImportedProfileResult = {
  found: boolean;
  read: string[];
  skipped: string[];
  profile: {
    title: string | null;
    headline: string | null;
    skills: string[];
    highlights: PortfolioItem[];
  } | null;
};

export type Opportunity = {
  id: string;
  user_id: string;
  source_id: string | null;
  external_id: string;
  title: string | null;
  body: string | null;
  url: string | null;
  author: string | null;
  posted_at: string | null;
  fit_score: number | null;
  fit_rationale: string | null;
  fit_evidence: { evidence?: (string | EvidenceItem)[]; concerns?: string[] } | null;
  status: "new" | "scored" | "pitched" | "dismissed" | "converted";
  /** Whether the posting itself is still real. Checked with a plain HTTP
   *  request, not a browser -- see apps/agent/src/clockwork/sources/verify.py. */
  link_status: "unchecked" | "live" | "closed" | "gone" | "unreachable";
  link_checked_at: string | null;
  link_note: string | null;
  link_final_url: string | null;
  deal_id: string | null;
  /** The deal this posting became, once its pitch was approved -- carries
   *  the conversation to link to. */
  deal?: { thread_id: string; stage: string } | null;
  created_at: string;
  updated_at: string;
};

export type LinkCheckReport = {
  checked: number;
  live: number;
  closed: number;
  gone: number;
  unreachable: number;
  skipped: number;
};

/** Counted in the database over every non-dismissed row, which is why
 *  the screen's header stays true on page four. */
export type OpportunityStats = {
  total: number;
  scored: number;
  by_source: Record<string, number>;
};

export type Source = {
  id: string;
  kind: string;
  name: string;
  enabled: boolean;
  last_fetched_at: string | null;
  last_error: string | null;
};

export type SyncReport = {
  total: number;
  sources: { kind: string; ok: boolean; fetched?: number; error?: string }[];
};

export type KickoffResult = {
  /** The run that recorded all of it, for "See every step". */
  run_id?: string;
  sourced: SyncReport;
  links: LinkCheckReport;
  scored: { scored: number; failed: number };
  pitched: { opportunity_id: string; approval_id: string }[];
  pitch_errors: { opportunity_id: string; error: string }[];
  /** A stage that didn't finish, by name ("links", "scoring",
   *  "pitching"). The rest of the response is still real. */
  errors?: Partial<Record<"links" | "scoring" | "pitching", string>>;
};

export type QuoteLineItem = {
  description: string;
  quantity: number;
  unit: string;
  unit_price: number;
  amount: number;
};

export type Quote = {
  id: string;
  user_id: string;
  deal_id: string;
  currency: string;
  line_items: QuoteLineItem[];
  subtotal: number;
  total: number;
  timeline: string | null;
  assumptions: string[];
  exclusions: string[];
  payment_terms: string | null;
  valid_until: string | null;
  status: "draft" | "sent" | "accepted" | "declined" | "expired" | "void";
  sent_at: string | null;
  decided_at: string | null;
  created_at: string;
  updated_at: string;
};

export type Invoice = {
  id: string;
  user_id: string;
  deal_id: string;
  quote_id: string | null;
  number: string;
  currency: string;
  amount: number;
  line_items: QuoteLineItem[];
  payment_terms: string | null;
  status: "draft" | "sent" | "paid" | "void";
  issued_at: string | null;
  due_at: string | null;
  paid_at: string | null;
  chase_count: number;
  last_chased_at: string | null;
  created_at: string;
  updated_at: string;
};

/** chase_payment returns one of two shapes: it drafted a reminder, or it
 * correctly decided there was nothing to chase. */
export type ChaseResult =
  | { action: "none"; reason: string }
  | {
      action: "chase_drafted";
      approval_id: string;
      invoice_id: string;
      days_overdue: number;
      body: string;
    };

export type SearchHit = {
  kind: "opportunity" | "thread" | "message" | "deal" | "invoice" | "run";
  id: string;
  title: string;
  subtitle: string | null;
  href: string;
  meta: string | null;
};

export type SearchResult = {
  query: string;
  hits: SearchHit[];
  note: string | null;
};

export type AccountRecord = {
  id: string;
  /** The address this workspace can be signed back into with. Null for
   *  a workspace created before sign-in existed, or by the seed script. */
  email: string | null;
  created_at: string;
  last_seen_at: string;
};

export type Summary = {
  now: string;
  pending_approvals: number;
  running: boolean;
  spent_today_usd: number;
  daily_cap_usd: number;
  pending_tasks: number;
  next_task: { kind: string; due_at: string; reason: string | null } | null;
};

export type Workflow = {
  key: string;
  name: string;
  blurb: string;
  tools: string[];
  state: string;
  tone: "pending" | "done" | "idle";
  waiting: number;
  last_at: string | null;
  /** What the lane actually produced -- opportunities, pitches, quotes,
   *  reminders. Counted from domain rows, not from the event log. */
  produced: number;
  calls: number;
  cost_usd: number;
};

export type Overview = {
  summary: Summary;
  metrics: {
    opportunities_scored: number;
    opportunities_strong: number;
    opportunities_total: number;
    pending_approvals: number;
    quotes_out: number;
    quotes_accepted: number;
    outstanding_usd: number;
    collected_usd: number;
    overdue_count: number;
    avg_days_to_paid: number | null;
  };
  runs: {
    total: number;
    success_rate: number | null;
    last_at: string | null;
    recent: AgentRun[];
  };
  workflows: Workflow[];
  activity: {
    id: string;
    run_id: string;
    kind: string;
    tool: string | null;
    text: string;
    cost_usd: number | null;
    at: string;
  }[];
  cost_series: { day: string; usd: number }[];
  scheduled: {
    kind: string;
    subject_type: string;
    due_at: string;
    reason: string | null;
  }[];
};

export type AgentRun = {
  id: string;
  user_id: string;
  trigger_type: "message" | "schedule" | "manual";
  trigger_ref: string | null;
  status: "running" | "completed" | "failed";
  started_at: string;
  completed_at: string | null;
  outcome: string | null;
  total_cost_usd: number;
  error: string | null;
};

export type AgentEvent = {
  id: string;
  run_id: string;
  user_id: string;
  seq: number;
  kind: "model_call" | "tool_call" | "tool_result" | "decision" | "error";
  tool_name: string | null;
  payload: Record<string, unknown>;
  rationale: string | null;
  latency_ms: number | null;
  input_tokens: number | null;
  output_tokens: number | null;
  cost_usd: number | null;
  created_at: string;
};

/** Statuses that mean "the server wasn't ready", not "the request was wrong". */
const TRANSIENT = new Set([502, 503, 504]);

/** Waits between attempts for a read that failed transiently. Short, because
 *  a person is looking at a loading page while these run. */
const READ_RETRY_DELAYS_MS = [700, 1800];

async function request(path: string, account: string, init?: RequestInit) {
  const method = (init?.method ?? "GET").toUpperCase();
  const send = () =>
    fetch(`${apiBase()}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        "X-Clockwork-Account": account,
        ...init?.headers,
      },
    });

  // Reads retry a couple of times on a network failure or a gateway error.
  // The API runs serverless: after a quiet spell the first request lands on
  // a cold instance, and one failed attempt used to put "Can't reach the
  // agent" in front of whoever happened to arrive first. Writes never
  // retry -- a POST that timed out may still have happened, and doing it
  // again could draft a second pitch or approve something twice.
  let res: Response | undefined;
  for (let attempt = 0; ; attempt += 1) {
    const canRetry = method === "GET" && attempt < READ_RETRY_DELAYS_MS.length;
    try {
      res = await send();
      if (!canRetry || !TRANSIENT.has(res.status)) break;
    } catch (err) {
      if (!canRetry) throw err;
    }
    await new Promise((resolve) => setTimeout(resolve, READ_RETRY_DELAYS_MS[attempt]));
  }

  if (!res) throw new ApiError(0, "Couldn't reach Clockwork. Check your connection and try again.");
  if (!res.ok) {
    const body = await res.text().catch(() => "");
    throw new ApiError(res.status, readableError(res.status, body));
  }
  return res;
}

/** A failed API call, with a message fit to show a person. The status is
 *  kept so a screen can act on a specific case (409, 401) rather than
 *  matching on wording. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** FastAPI answers `{"detail": "..."}`, or a list of field errors for a
 *  validation failure. Screens used to print the whole thing -- method,
 *  path, status and raw JSON -- straight into the UI. */
function readableError(status: number, body: string): string {
  try {
    const detail = (JSON.parse(body) as { detail?: unknown }).detail;
    if (typeof detail === "string" && detail.trim()) return detail;
    if (Array.isArray(detail) && detail.length) {
      const first = detail[0] as { msg?: string; loc?: unknown[] };
      const field = Array.isArray(first.loc) ? first.loc[first.loc.length - 1] : null;
      if (first.msg) return field ? `${String(field)}: ${first.msg}` : first.msg;
    }
  } catch {
    /* not JSON: fall through to a plain message */
  }
  if (status === 429) return "Too many requests right now. Wait a minute and try again.";
  if (status >= 500) return "Something went wrong on our side. Try again in a moment.";
  return "That didn't work. Try again.";
}

async function apiFetch<T>(path: string, account: string, init?: RequestInit): Promise<T> {
  const res = await request(path, account, init);
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

/** One page of a list, and how many there are in total. */
export type Page<T> = { items: T[]; total: number };

export type PageQuery = { limit?: number; offset?: number };

export function pageQuery({ limit, offset }: PageQuery = {}): string {
  const params = new URLSearchParams();
  if (limit !== undefined) params.set("limit", String(limit));
  if (offset) params.set("offset", String(offset));
  const query = params.toString();
  return query ? `?${query}` : "";
}

/**
 * A list route, plus the total the backend put in `X-Total-Count`.
 *
 * If that header is missing the total falls back to what actually
 * arrived rather than to zero, so a pager renders "1-20 of 20" instead
 * of claiming an empty list it just finished drawing. It goes missing
 * for a real reason and not only in theory: the header has to be named
 * in the API's CORS `expose_headers`, and without that the browser hands
 * this code a response it is not allowed to read it from.
 */
async function apiPage<T>(
  path: string,
  account: string,
  init?: RequestInit,
): Promise<Page<T>> {
  const res = await request(path, account, init);
  const items = (await res.json()) as T[];
  const header = res.headers.get("X-Total-Count");
  const total = header === null ? items.length : Number(header);
  return { items, total: Number.isFinite(total) ? total : items.length };
}

export const api = {
  /** `status: "decided"` is the history: sent, rejected or failed. */
  listApprovals: (account: string, status: "pending" | "decided" = "pending") =>
    apiFetch<Approval[]>(`/approvals?status=${status}`, account, { cache: "no-store" }),
  approve: (account: string, id: string) =>
    apiFetch<{ status: string }>(`/approvals/${id}/approve`, account, { method: "POST" }),
  reject: (account: string, id: string) =>
    apiFetch<{ status: string }>(`/approvals/${id}/reject`, account, { method: "POST" }),
  editApproval: (account: string, id: string, payload: Record<string, unknown>) =>
    apiFetch<Approval>(`/approvals/${id}`, account, {
      method: "PATCH",
      body: JSON.stringify({ payload }),
    }),

  listThreads: (account: string, page?: PageQuery) =>
    apiPage<Thread>(`/threads${pageQuery(page)}`, account, { cache: "no-store" }),
  getThread: (account: string, id: string) =>
    apiFetch<{ thread: Thread; messages: Message[]; deal: Deal | null }>(`/threads/${id}`, account, {
      cache: "no-store",
    }),
  /** Paste in what a client wrote back; the agent qualifies it and drafts a reply. */
  logReply: (account: string, threadId: string, body: string) =>
    apiFetch<{ thread_id: string; run_id: string | null; run_status: string }>(
      `/threads/${threadId}/messages`,
      account,
      { method: "POST", body: JSON.stringify({ body }) },
    ),

  search: (account: string, q: string) =>
    apiFetch<SearchResult>(`/search?q=${encodeURIComponent(q)}`, account, { cache: "no-store" }),

  summary: (account: string) =>
    apiFetch<Summary>(`/summary`, account, { cache: "no-store" }),
  overview: (account: string) =>
    apiFetch<Overview>(`/overview`, account, { cache: "no-store" }),

  listDeals: (account: string, page?: PageQuery) =>
    apiPage<Deal>(`/deals${pageQuery(page)}`, account, { cache: "no-store" }),
  quoteDeal: (account: string, dealId: string) =>
    apiFetch<{ approval_id: string; quote_id: string; total: number; currency: string; body: string }>(
      `/deals/${dealId}/quote`,
      account,
      { method: "POST" },
    ),

  listQuotes: (account: string) =>
    apiFetch<Quote[]>(`/quotes`, account, { cache: "no-store" }),
  /** Human-only: the agent has no tool for these three. */
  acceptQuote: (account: string, id: string) =>
    apiFetch<Quote>(`/quotes/${id}/accepted`, account, { method: "POST" }),
  declineQuote: (account: string, id: string) =>
    apiFetch<Quote>(`/quotes/${id}/declined`, account, { method: "POST" }),
  invoiceQuote: (account: string, id: string) =>
    apiFetch<{ approval_id: string; invoice_id: string; number: string; body: string }>(
      `/quotes/${id}/invoice`,
      account,
      { method: "POST" },
    ),

  listInvoices: (account: string) =>
    apiFetch<Invoice[]>(`/invoices`, account, { cache: "no-store" }),
  markInvoicePaid: (account: string, id: string) =>
    apiFetch<Invoice>(`/invoices/${id}/paid`, account, { method: "POST" }),
  chaseInvoice: (account: string, id: string) =>
    apiFetch<ChaseResult>(`/invoices/${id}/chase`, account, { method: "POST" }),

  listOpportunities: (account: string, page?: PageQuery) =>
    apiPage<Opportunity>(`/opportunities${pageQuery(page)}`, account, { cache: "no-store" }),
  /** Totals across the whole workspace, not across the page on screen --
   *  a count that shrinks as you paginate is worse than no count. */
  opportunityStats: (account: string) =>
    apiFetch<OpportunityStats>(`/opportunities/stats`, account, { cache: "no-store" }),
  listSources: (account: string) =>
    apiFetch<Source[]>(`/sources`, account, { cache: "no-store" }),
  syncOpportunities: (account: string) =>
    apiFetch<SyncReport>(`/opportunities/sync`, account, { method: "POST" }),
  verifyLinks: (account: string, limit = 40, force = false) =>
    apiFetch<LinkCheckReport>(`/opportunities/verify`, account, {
      method: "POST",
      body: JSON.stringify({ limit, force }),
    }),
  scoreOpportunities: (account: string, limit = 10) =>
    apiFetch<{
      scored: number;
      failed: number;
      /** Postings ruled out without a model call, by reason. */
      skipped?: Record<string, number>;
      results?: { fit_score: number }[];
    }>(`/opportunities/score`, account, {
      method: "POST",
      body: JSON.stringify({ limit }),
    }),
  pitchOpportunity: (account: string, id: string) =>
    apiFetch<{ approval_id: string; opportunity_id: string; body: string }>(
      `/opportunities/${id}/pitch`,
      account,
      { method: "POST" },
    ),
  /** Onboarding's one call: source, score, and pitch the best match. */
  kickoff: (account: string, scoreLimit = 10, pitchTop = 1) =>
    apiFetch<KickoffResult>(`/kickoff`, account, {
      method: "POST",
      body: JSON.stringify({ score_limit: scoreLimit, pitch_top: pitchTop }),
    }),
  dismissOpportunity: (account: string, id: string) =>
    apiFetch<Opportunity>(`/opportunities/${id}/dismiss`, account, { method: "POST" }),

  /** Reads a GitHub account, a site and a pasted CV into a suggestion.
   *  Saves nothing -- the caller shows it back for confirmation. */
  importProfile: (
    account: string,
    body: { github?: string | null; website?: string | null },
  ) =>
    apiFetch<ImportedProfileResult>(`/profile/import`, account, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  getProfile: (account: string) =>
    apiFetch<Profile | null>(`/profile`, account, { cache: "no-store" }),
  saveProfile: (account: string, profile: Omit<Profile, "id" | "user_id">) =>
    apiFetch<Profile>(`/profile`, account, { method: "PUT", body: JSON.stringify(profile) }),

  listRuns: (account: string, page?: PageQuery) =>
    apiPage<AgentRun>(`/runs${pageQuery({ limit: 20, ...page })}`, account, {
      cache: "no-store",
    }),
  getRun: (account: string, id: string) =>
    apiFetch<AgentRun>(`/runs/${id}`, account, { cache: "no-store" }),

  /** Not an apiFetch call -- EventSource can't send custom headers, so
   * the workspace id rides in the query string instead (matches
   * apps/agent's /runs/{id}/events route). */
  runEventsUrl: (account: string, runId: string) =>
    `${API_URL}/runs/${runId}/events?account=${encodeURIComponent(account)}`,

  /** Who this workspace is -- shown in Settings so someone can see
   *  which address they would sign back in with. */
  getAccount: (account: string) =>
    apiFetch<AccountRecord>(`/accounts/me`, account, { cache: "no-store" }),
  /** Deletes the workspace and everything in it. No undo. */
  deleteAccount: (account: string) =>
    apiFetch<{ deleted: boolean }>(`/accounts/me`, account, { method: "DELETE" }),

  clock: (account: string) => apiFetch<{ now: string }>(`/clock`, account, { cache: "no-store" }),
  advanceClock: (account: string, days: number) =>
    apiFetch<{ now: string; fired: unknown[] }>(`/clock/advance`, account, {
      method: "POST",
      body: JSON.stringify({ days }),
    }),
  resetClock: (account: string) =>
    apiFetch<{ now: string }>(`/clock/reset`, account, { method: "POST" }),
};
