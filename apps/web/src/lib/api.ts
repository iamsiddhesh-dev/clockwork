/**
 * Thin client for the Clockwork agent API (apps/agent).
 *
 * Every call takes the signed-in user's Supabase access token as its first
 * argument and sends it as `Authorization: Bearer`. Server pages get it from
 * the session cookie (lib/account-server.ts), client components from
 * /auth/token (lib/account.ts). apps/agent's auth.py checks it on every call.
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
  /** `held`: approved, and can still be taken back. `approved`: carried out,
   *  and its letter is on the way. `failed`: the letter could not go. */
  status: "pending" | "held" | "approved" | "rejected" | "executed" | "failed";
  /** Seconds left of the hold, when it is held. */
  held_for: number | null;
  /** Why the last yes could not be carried out. It waits for another. */
  last_error: string | null;
  contact_name: string | null;
  amount: number | null;
  currency: string | null;
  invoice_number: string | null;
  invoice_status: Invoice["status"] | null;
  due_at: string | null;
  chase_count: number | null;
  fit_score: number | null;
  opportunity_title: string | null;
  /** What the deal on its conversation is for. */
  work: string | null;
  /** How it would go out if approved now. Only on pending ones. */
  delivery?: Delivery;
  /** What carried it, once sent. Only on decided ones. */
  delivered_via?: "gmail" | "stub" | null;
  /** Why it could not be sent. */
  delivery_error?: string | null;
  decided_at: string | null;
  executed_at: string | null;
  created_at: string;
};

export type Delivery = {
  /** `stub`: only recorded, and the freelancer sends it. */
  transport: "gmail" | "stub";
  to_email: string | null;
  subject: string | null;
  sent_from: string | null;
  /** Why Clockwork does not send this one itself. */
  why_not: string | null;
  /** Why it cannot be approved at all right now. */
  blocked: string | null;
};

export type MailboxState = {
  /** Whether this deployment can connect a Gmail account. */
  available: boolean;
  mailbox: {
    email: string;
    /** `lapsed`: Google no longer accepts the connection. */
    status: "connected" | "lapsed";
    daily_cap: number;
    sent_today: number;
    connected_at: string;
    /** When the inbox was last looked at for replies. */
    checked_at: string | null;
    /** The last email from a client, and the last to one. */
    last_reply_at: string | null;
    last_reply_from: string | null;
    last_letter_at: string | null;
    last_letter_to: string | null;
  } | null;
};

export type Suppression = {
  id: string;
  email: string;
  reason: "opt_out" | "manual";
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
  /** Why an intake form message is held as spam. Null: it is not. */
  spam_reason: string | null;
  /** The client wrote after this conversation was last opened. In lists. */
  unread?: boolean;
};

export type Message = {
  id: string;
  thread_id: string;
  user_id: string;
  direction: "inbound" | "outbound";
  body: string;
  sent_at: string;
  created_at: string;
  /** Set on a reply read from Gmail, with the address it came from. */
  gmail_message_id: string | null;
  sender: string | null;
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

export type ProfilePatch = Partial<
  Omit<Profile, "id" | "user_id" | "links"> & { links: { github?: string; website?: string } }
>;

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
  /** False when no model had room and these are the repositories as they are. */
  summarised?: boolean;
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
  fit_evidence: {
    evidence?: (string | EvidenceItem)[];
    concerns?: string[];
    /** Set when no model gave the score: it counts shared skill names. */
    method?: "keywords";
  } | null;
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
  /** Unscored postings that scoring would send to the model. */
  to_score: number;
  /** Good fits nobody has written to. */
  worth: number;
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

export type ScoreReport = {
  scored: number;
  failed: number;
  /** Postings ruled out without a model call, by reason. */
  skipped: Record<string, number>;
  fit_scores: number[];
};

export type QuoteReport = {
  approval_id: string;
  quote_id: string;
  total: number;
  currency: string;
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

/** What a `202` answers: the work goes on in the background as this run.
 *  Follow it with followRun (lib/follow-run.ts); its `outcome` says what
 *  came of it, and followResult gets what a screen shows beyond that. */
export type Accepted = { run_id: string };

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
  /** The address this workspace signs in with. Null for the anonymous demo. */
  email: string | null;
  /** Signed in with "Try the demo": no email, gone when the session is. */
  anonymous: boolean;
  created_at: string;
  last_seen_at: string;
};

/** Where a client stands (apps/agent's clients.py). */
export type ClientState =
  | "undelivered"
  | "letter"
  | "spam"
  | "sending"
  | "writing"
  | "answer"
  | "late"
  | "to_invoice"
  | "owing"
  | "paid"
  | "lost"
  | "quoted"
  | "waiting"
  | "new";

export type ClientRow = {
  /** The conversation's id. */
  id: string;
  name: string | null;
  state: ClientState;
  action_type: string | null;
  /** Reminders already sent, for a reminder that waits. */
  count: number | null;
  /** The invoice's number, or what the work is. */
  about: string | null;
  amount: number | null;
  currency: string | null;
  due_at: string | null;
  at: string;
};

export type MoneyRow = {
  kind: "invoice" | "quote";
  id: string;
  thread_id: string;
  name: string | null;
  number: string | null;
  about: string | null;
  amount: number;
  currency: string;
  status: "draft" | "sent" | "paid" | "accepted" | "expired";
  due_at: string | null;
  paid_at: string | null;
  chase_count: number;
  at: string;
  /** The letter about it that is waiting or on its way, if there is one. */
  letter_status: Approval["status"] | null;
  letter_action: string | null;
};

export type ClientPage = {
  now: string;
  client: ClientRow;
  thread: Thread;
  messages: Message[];
  deal: Deal | null;
  letter: Letter | null;
  money: MoneyRow[];
  can_quote: boolean;
  /** The next thing that will happen by itself. */
  check: { kind: string; due_at: string } | null;
};

export type ActivityRow = {
  id: string;
  status: AgentRun["status"];
  trigger_type: AgentRun["trigger_type"];
  started_at: string;
  outcome: string | null;
  error: string | null;
  cost_usd: number;
  job_kind: string | null;
  name: string | null;
  thread_id: string | null;
  opportunity_id: string | null;
};

export type Activity = {
  now: string;
  rows: ActivityRow[];
  total: number;
  /** Started in the last day. */
  recent: number;
};

/** A mark on the clock across the top. */
export type Moment = {
  /** `letter`: waiting for a yes. `next`: a check-in that is due then. */
  kind: "received" | "letter" | "sending" | "sent" | "scored" | "next";
  /** The letter's action, or the check-in's kind. */
  action: string | null;
  id: string;
  at: string;
  name: string | null;
  thread_id: string | null;
  text: string | null;
};

/** Something that will not move until the freelancer does something. */
export type Need = {
  kind:
    | "letter"
    | "undelivered"
    | "answer"
    | "spam"
    | "late"
    | "to_invoice"
    | "mailbox"
    | "gave_up";
  id: string;
  thread_id: string | null;
  name: string | null;
  action_type: string | null;
  about: string | null;
  amount: number | null;
  currency: string | null;
  fit_score: number | null;
  /** Reminders already sent, or jobs that gave up. */
  count: number | null;
  since: string | null;
};

export type Today = {
  now: string;
  /** Whoever has waited longest first. */
  needs: Need[];
  working: {
    kind: "sending" | "agent";
    id: string;
    action_type: string | null;
    status: string;
    name: string | null;
    thread_id: string | null;
    label: string | null;
    at: string;
  }[];
  upcoming: {
    id: string;
    kind: string;
    due_at: string;
    name: string | null;
    thread_id: string | null;
    about: string | null;
    amount: number | null;
    currency: string | null;
  }[];
  /** Until there is anyone to write to: what there is to start from. */
  first_day: {
    leads: number;
    strong: number;
    mailbox_available: boolean;
    mailbox_connected: boolean;
  } | null;
};

export type Letter = {
  approval: Approval;
  thread: Thread | null;
  messages: Message[];
  deal: Deal | null;
  opportunity: Opportunity | null;
};

export type Summary = {
  now: string;
  /** Whose workspace it is. */
  name: string | null;
  mailbox: "connected" | "lapsed" | null;
  /** Whether the clock can be moved on. */
  demo: boolean;
  moments: Moment[];
  /** Letters on their way. */
  sending: number;
  /** Conversations with something new in them. */
  unread: number;
  /** Invoices past their date. */
  late: number;
  /** Jobs that gave up. */
  failed: number;
  pending_approvals: number;
  running: boolean;
  spent_today_usd: number;
  daily_cap_usd: number;
  pending_tasks: number;
  next_task: { kind: string; due_at: string; reason: string | null } | null;
  /** Whether this workspace runs the deployment, and may open the ops page. */
  owner: boolean;
};

type Quota = { capacity: number; left: number } | null;

/** What the ops page shows, across every workspace (apps/agent's ops.py).
 *  Times are in seconds. A percentile is null when nothing was counted. */
export type Ops = {
  queue: {
    kind: string;
    due: number;
    later: number;
    running: number;
    dead: number;
    oldest_seconds: number | null;
  }[];
  lag: { waiting: boolean; n: number; p50: number; p95: number }[];
  dead: {
    id: string;
    kind: string;
    attempts: number;
    finished_at: string | null;
    error: string | null;
  }[];
  leases_expired: number;
  calls: {
    budget: string;
    served: number;
    limited: number;
    failed: number;
    skipped: number;
    limited_rate: number | null;
    served_share: number | null;
  }[];
  allowances: {
    budget: string;
    requests_day: Quota;
    tokens_day: Quota;
    paused_until: string | null;
  }[];
  spent_today: { model_id: string; requests: number; tokens: number }[];
  approvals: {
    decided: number;
    decide_p50: number | null;
    decide_p95: number | null;
    sent: number;
    send_p50: number | null;
    send_p95: number | null;
    pending: number;
    oldest_pending_seconds: number | null;
  };
  window: { call_hours: number; lag_days: number; approval_days: number };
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
  /** The job that started this run or carries it on. */
  job_id?: string | null;
};

/** One execution of background work: a scheduled check, or something a
 *  person asked for with a button. */
export type Job = {
  id: string;
  kind: string;
  payload: Record<string, unknown>;
  status: "queued" | "leased" | "succeeded" | "dead";
  attempts: number;
  max_attempts: number;
  last_error: string | null;
  run_after: string;
  finished_at: string | null;
  created_at: string;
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

/** Waits between attempts for a request that failed transiently. Short,
 *  because a person is looking at the screen while these run. */
const RETRY_DELAYS_MS = [700, 1800];

async function request(path: string, token: string, init?: RequestInit) {
  const method = (init?.method ?? "GET").toUpperCase();
  const repeatable = method === "GET" || new Headers(init?.headers).has("Idempotency-Key");
  const send = () =>
    fetch(`${apiBase()}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
        ...init?.headers,
      },
    });

  // Reads retry a couple of times on a network failure or a gateway error.
  // The API runs serverless: after a quiet spell the first request lands on
  // a cold instance, and one failed attempt used to put "Can't reach the
  // agent" in front of whoever happened to arrive first. A write that
  // failed that way may still have happened, so it retries only when it
  // carries an Idempotency-Key (see `write`): the API then answers the
  // repeat with what the first attempt did instead of doing it again.
  let res: Response | undefined;
  for (let attempt = 0; ; attempt += 1) {
    const canRetry = repeatable && attempt < RETRY_DELAYS_MS.length;
    try {
      res = await send();
      if (!canRetry || !TRANSIENT.has(res.status)) break;
    } catch (err) {
      if (!canRetry) throw err;
    }
    await new Promise((resolve) => setTimeout(resolve, RETRY_DELAYS_MS[attempt]));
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

async function apiFetch<T>(path: string, token: string, init?: RequestInit): Promise<T> {
  const res = await request(path, token, init);
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

/**
 * A write that is safe to retry. The key names this one action, so every
 * attempt `request` makes at it counts as the same request.
 *
 * Only for routes that take the header (`once` in apps/agent's api.py). The
 * others ignore it, and would do the work again.
 */
function write<T>(path: string, token: string, method = "POST", body?: unknown): Promise<T> {
  return apiFetch<T>(path, token, {
    method,
    headers: { "Idempotency-Key": crypto.randomUUID() },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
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
  token: string,
  init?: RequestInit,
): Promise<Page<T>> {
  const res = await request(path, token, init);
  const items = (await res.json()) as T[];
  const header = res.headers.get("X-Total-Count");
  const total = header === null ? items.length : Number(header);
  return { items, total: Number.isFinite(total) ? total : items.length };
}

export const api = {
  /** `sending`: approved and not gone yet. `decided`: the history. */
  listApprovals: (token: string, status: "pending" | "sending" | "decided" = "pending") =>
    apiFetch<Approval[]>(`/approvals?status=${status}`, token, { cache: "no-store" }),
  getApproval: (token: string, id: string) =>
    apiFetch<Letter>(`/approvals/${id}`, token, { cache: "no-store" }),
  /** Held for `held_for` seconds before anything happens. The run ends when
   *  the letter is delivered. */
  approve: (token: string, id: string) =>
    write<Accepted & { status: "held"; held_for: number }>(`/approvals/${id}/approve`, token),
  /** Take back a yes that is still held, or a no. */
  undo: (token: string, id: string) =>
    write<{ status: "pending" }>(`/approvals/${id}/undo`, token),
  reject: (token: string, id: string) =>
    write<{ status: string }>(`/approvals/${id}/reject`, token),
  editApproval: (token: string, id: string, payload: Record<string, unknown>) =>
    write<Approval>(`/approvals/${id}`, token, "PATCH", { payload }),

  /** The conversation has been read up to this message. */
  markRead: (token: string, threadId: string, messageId: string) =>
    apiFetch<void>(`/threads/${threadId}/read`, token, {
      method: "POST",
      body: JSON.stringify({ message_id: messageId }),
    }),
  /** Paste in what a client wrote back; the agent qualifies it and drafts a reply. */
  logReply: (token: string, threadId: string, body: string) =>
    write<Accepted>(`/threads/${threadId}/messages`, token, "POST", { body }),

  /** Say a held message is a real one; the agent then answers it. */
  notSpam: (token: string, threadId: string) =>
    write<Accepted>(`/threads/${threadId}/not-spam`, token),

  setContactEmail: (token: string, threadId: string, email: string | null) =>
    write<Thread>(`/threads/${threadId}`, token, "PATCH", { contact_email: email }),

  getMailbox: (token: string) =>
    apiFetch<MailboxState>(`/mailbox`, token, { cache: "no-store" }),
  /** Google's consent page, to send the browser to. */
  connectMailbox: (token: string) =>
    apiFetch<{ url: string }>(`/mailbox/connect`, token, { method: "POST" }),
  /** The code Google sent the browser back with works once: never retried. */
  finishMailbox: (token: string, code: string, state: string) =>
    apiFetch<MailboxState>(`/mailbox/callback`, token, {
      method: "POST",
      body: JSON.stringify({ code, state }),
    }),
  /** Look for replies now instead of in a few minutes. The run's outcome says
   *  how many came. */
  checkMailbox: (token: string) =>
    apiFetch<Accepted>(`/mailbox/check`, token, { method: "POST" }),
  disconnectMailbox: (token: string) =>
    apiFetch<MailboxState>(`/mailbox`, token, { method: "DELETE" }),
  /** Who is not to get email. */
  listSuppressions: (token: string) =>
    apiFetch<Suppression[]>(`/suppressions`, token, { cache: "no-store" }),
  /** `reason` is for putting one back as it was. */
  addSuppression: (token: string, email: string, reason: Suppression["reason"] = "manual") =>
    write<{ email: string }>(`/suppressions`, token, "POST", { email, reason }),
  removeSuppression: (token: string, id: string) =>
    write<{ removed: boolean }>(`/suppressions/${id}`, token, "DELETE"),

  listClients: (token: string) =>
    apiFetch<{ now: string; rows: ClientRow[] }>(`/clients`, token, { cache: "no-store" }),
  getClient: (token: string, threadId: string) =>
    apiFetch<ClientPage>(`/clients/${threadId}`, token, { cache: "no-store" }),
  money: (token: string) =>
    apiFetch<{ now: string; rows: MoneyRow[] }>(`/money`, token, { cache: "no-store" }),
  activity: (token: string, page?: PageQuery) =>
    apiFetch<Activity>(`/activity${pageQuery(page)}`, token, { cache: "no-store" }),
  getActivity: (token: string, runId: string) =>
    apiFetch<ActivityRow>(`/activity/${runId}`, token, { cache: "no-store" }),
  getOpportunity: (token: string, id: string) =>
    apiFetch<{ opportunity: Opportunity; letter: Letter | null }>(`/opportunities/${id}`, token, {
      cache: "no-store",
    }),
  restoreOpportunity: (token: string, id: string) =>
    write<Opportunity>(`/opportunities/${id}/restore`, token),

  search: (token: string, q: string) =>
    apiFetch<SearchResult>(`/search?q=${encodeURIComponent(q)}`, token, { cache: "no-store" }),

  summary: (token: string) =>
    apiFetch<Summary>(`/summary`, token, { cache: "no-store" }),
  today: (token: string) => apiFetch<Today>(`/today`, token, { cache: "no-store" }),

  /** Prices the deal in the background; the run's result is a QuoteReport. */
  quoteDeal: (token: string, dealId: string) =>
    write<Accepted>(`/deals/${dealId}/quote`, token),

  /** Human-only: the agent has no tool for these three. */
  acceptQuote: (token: string, id: string) =>
    write<Quote>(`/quotes/${id}/accepted`, token),
  declineQuote: (token: string, id: string) =>
    write<Quote>(`/quotes/${id}/declined`, token),
  invoiceQuote: (token: string, id: string) =>
    write<{ approval_id: string; invoice_id: string; number: string; body: string }>(
      `/quotes/${id}/invoice`,
      token,
    ),

  markInvoicePaid: (token: string, id: string) =>
    write<Invoice>(`/invoices/${id}/paid`, token),
  /** Takes back the mark made at `paidAt`. A reminder it turned down waits for
   *  a yes again. */
  undoInvoicePaid: (token: string, id: string, paidAt: string) =>
    write<Invoice>(`/invoices/${id}/paid/undo`, token, "POST", { paid_at: paidAt }),
  /** Drafts the next reminder in the background. */
  chaseInvoice: (token: string, id: string) =>
    write<Accepted>(`/invoices/${id}/chase`, token),

  listOpportunities: (token: string, page?: PageQuery) =>
    apiPage<Opportunity>(`/opportunities${pageQuery(page)}`, token, { cache: "no-store" }),
  /** Totals across the whole workspace, not across the page on screen --
   *  a count that shrinks as you paginate is worse than no count. */
  opportunityStats: (token: string) =>
    apiFetch<OpportunityStats>(`/opportunities/stats`, token, { cache: "no-store" }),
  listSources: (token: string) =>
    apiFetch<Source[]>(`/sources`, token, { cache: "no-store" }),
  /** These four go on in the background. The result of each is a SyncReport,
   *  a LinkCheckReport, a ScoreReport and the pitch's approval id. */
  syncOpportunities: (token: string) => write<Accepted>(`/opportunities/sync`, token),
  verifyLinks: (token: string, limit = 40, force = false) =>
    write<Accepted>(`/opportunities/verify`, token, "POST", { limit, force }),
  scoreOpportunities: (token: string, limit = 10) =>
    write<Accepted>(`/opportunities/score`, token, "POST", { limit }),
  pitchOpportunity: (token: string, id: string) =>
    write<Accepted>(`/opportunities/${id}/pitch`, token),
  dismissOpportunity: (token: string, id: string) =>
    write<Opportunity>(`/opportunities/${id}/dismiss`, token),

  /** Reads a GitHub account and a site into a suggestion, in the background;
   *  the run's result is an ImportedProfileResult. Saves nothing -- the
   *  caller shows it back for confirmation. */
  importProfile: (
    token: string,
    body: { github?: string | null; website?: string | null },
  ) => write<Accepted>(`/profile/import`, token, "POST", body),

  getProfile: (token: string) =>
    apiFetch<Profile | null>(`/profile`, token, { cache: "no-store" }),
  saveProfile: (token: string, profile: Omit<Profile, "id" | "user_id">) =>
    write<Profile>(`/profile`, token, "PUT", profile),
  /** Save only these. Inside `rates` and `links` a key not sent is kept. */
  patchProfile: (token: string, patch: ProfilePatch) =>
    write<Profile>(`/profile`, token, "PATCH", patch),

  getRun: (token: string, id: string) =>
    apiFetch<AgentRun>(`/runs/${id}`, token, { cache: "no-store" }),

  /** The deployment's own numbers. 404 to anyone but its owner. */
  ops: (token: string) => apiFetch<Ops>(`/ops`, token, { cache: "no-store" }),

  /** Background jobs that gave up, newest first, each with why. */
  listDeadJobs: (token: string) =>
    apiPage<Job>(`/jobs?status=dead&limit=20`, token, { cache: "no-store" }),
  /** Sends a dead job back to the queue; the worker picks it up. */
  retryJob: (token: string, id: string) =>
    write<Job>(`/jobs/${id}/retry`, token),

  /** The run's events as they happen. Use followRun (lib/follow-run.ts),
   *  which reads and reopens it. */
  streamRunEvents: (token: string, runId: string, signal: AbortSignal) =>
    fetch(`${API_URL}/runs/${runId}/events`, {
      headers: { Authorization: `Bearer ${token}`, Accept: "text/event-stream" },
      cache: "no-store",
      signal,
    }),

  /** Makes the signed-in user's workspace. Safe to call again. */
  createAccount: (token: string) =>
    apiFetch<{ account_id: string; created: boolean }>(`/accounts`, token, { method: "POST" }),
  /** Fills an anonymous sign-in's new workspace with the demo freelancer. */
  startDemo: (token: string) =>
    apiFetch<{ account_id: string; seeded: boolean }>(`/demo`, token, { method: "POST" }),

  /** Who this workspace is -- shown in Settings. */
  getAccount: (token: string) =>
    apiFetch<AccountRecord>(`/accounts/me`, token, { cache: "no-store" }),
  /** Deletes the workspace and everything in it. No undo. */
  deleteAccount: (token: string) =>
    apiFetch<{ deleted: boolean }>(`/accounts/me`, token, { method: "DELETE" }),

  clock: (token: string) => apiFetch<{ now: string }>(`/clock`, token, { cache: "no-store" }),
  advanceClock: (token: string, days: number) =>
    apiFetch<{ now: string; fired: unknown[] }>(`/clock/advance`, token, {
      method: "POST",
      body: JSON.stringify({ days }),
    }),
  resetClock: (token: string) =>
    apiFetch<{ now: string }>(`/clock/reset`, token, { method: "POST" }),
};
