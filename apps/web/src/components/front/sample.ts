import type { LineMark } from "@/components/lines";
import type { PageKey } from "@/components/shell/nav";

/** The workspace inside the window on the front page: the demo's own people and
 *  letters, on its first morning, before anything was decided. */

export type LetterKey = "quote" | "reminder" | "pitch";
export type ListKey = Exclude<PageKey, "settings">;
export type Screen = ListKey | LetterKey;

export type Row = {
  mark: LineMark;
  name: string;
  what: string;
  amount?: string;
  when?: string;
  late?: boolean;
  /** The letter it opens. */
  opens?: LetterKey;
  /** What it says once that letter is approved. */
  then?: string;
};
export type List = {
  title: string;
  say: string;
  groups: { name: string; link?: ListKey; rows: Row[] }[];
  /** A button beside the title. */
  button?: string;
  band: Moment;
};
/** The label over the clock's mark, and whether an older mark shows as well. */
export type Moment = { label: string; when: string; past?: boolean; mark?: LineMark };

export type Letter = {
  kind: string;
  /** Who it is for, in a word. */
  short: string;
  name: string;
  about: string;
  big: string;
  of?: string;
  to: string;
  text: (string | string[])[];
  /** Where the work is. A pitch has none yet. */
  stage?: "send_quote" | "send_payment_chase";
  before: { title: string; items: { who: string; when: string; text: string[] }[] };
  notes: { title: string; say: string }[];
  band: Moment;
};

export const LETTER_KEYS: LetterKey[] = ["quote", "reminder", "pitch"];

const QUOTE: Row = {
  mark: "you",
  name: "Priya Shah",
  what: "Quote, Stripe subscription billing migration",
  amount: "$11,400",
  when: "09:02",
  opens: "quote",
};
const REMINDER: Row = {
  mark: "you",
  name: "Morgan Lee",
  what: "Reminder 3, billing audit and dunning rebuild",
  amount: "$4,750",
  when: "09:02",
  opens: "reminder",
};
const PITCH: Row = {
  mark: "you",
  name: "whitecliff_eng",
  what: "Pitch, Stripe Billing migration for a B2B SaaS",
  amount: "86 fit",
  when: "09:02",
  opens: "pitch",
};
const WAITING: Moment = { label: "Pitch for whitecliff_eng", when: "now, and 2 more" };

/** Today's one line under "Coming up", before and after the quote went. */
export const NOTHING_YET: Row = {
  mark: "next",
  name: "Nothing yet",
  what: "Check-ins appear here once a letter is out",
};
export const CHECK_IN: Row = {
  mark: "next",
  name: "Priya Shah",
  what: "Check in if there is no answer",
  when: "Dec 29",
};

export const LISTS: Record<ListKey, List> = {
  today: {
    title: "",
    say: "The rest runs by itself until you are back.",
    groups: [
      { name: "Your move", rows: [QUOTE, REMINDER, PITCH] },
      { name: "Coming up", link: "activity", rows: [NOTHING_YET] },
    ],
    band: { ...WAITING, past: true },
  },
  approvals: {
    title: "",
    say: "Nothing reaches a client until you say yes.",
    groups: [{ name: "Waiting for you", rows: [QUOTE, { ...REMINDER, what: "Reminder 3, INV-0001" }, PITCH] }],
    band: WAITING,
  },
  clients: {
    title: "Three clients",
    say: "What was said, quoted and owed, one client at a time.",
    groups: [
      {
        name: "Open",
        rows: [
          { ...QUOTE, what: "Quote is ready", then: "Quote approved", when: "Dec 19" },
          { ...REMINDER, what: "Reminder 3 is ready", then: "Reminder 3 approved", when: "Nov 20" },
        ],
      },
      {
        name: "Finished",
        rows: [{ mark: "done", name: "Jonas Berg", what: "Paid in full", amount: "$7,410", when: "Oct 21" }],
      },
    ],
    band: { label: "Reminder for Morgan", when: "now, and 1 more", past: true },
  },
  leads: {
    title: "One lead worth a pitch",
    say: "Scored against your work.",
    button: "Look for more",
    groups: [
      {
        name: "Your pitches",
        rows: [{ ...PITCH, what: "Pitch is ready", then: "Pitch approved", when: "Dec 21" }],
      },
      {
        name: "A good fit",
        rows: [
          {
            mark: "next",
            name: "Nordlys",
            what: "Contract React engineer, payments team",
            amount: "74 fit",
            when: "Dec 21",
          },
        ],
      },
      {
        name: "Probably not",
        rows: [
          { mark: "next", name: "closed_co", what: "No longer open", amount: "61 fit", when: "Dec 21" },
          {
            mark: "next",
            name: "Kestrel Labs",
            what: "Subscription analytics dashboard build",
            amount: "38 fit",
            when: "Dec 21",
          },
        ],
      },
    ],
    band: { label: "Pitch for whitecliff_eng", when: "now" },
  },
  money: {
    title: "$4,750 to collect",
    say: "One invoice, 14 days late.",
    groups: [
      {
        name: "Owed to you",
        rows: [
          {
            ...REMINDER,
            what: "INV-0001, billing audit and dunning rebuild",
            when: "14 days late",
            late: true,
          },
        ],
      },
      {
        name: "Quoted",
        rows: [
          {
            ...QUOTE,
            what: "Stripe subscription billing migration, not sent yet",
            then: "Stripe subscription billing migration",
          },
        ],
      },
      {
        name: "Paid",
        rows: [
          {
            mark: "done",
            name: "Jonas Berg",
            what: "INV-0002, checkout rebuild and retry logic",
            amount: "$7,410",
            when: "Dec 12",
          },
        ],
      },
    ],
    band: { label: "Reminder for Morgan", when: "now, and 1 more" },
  },
  activity: {
    title: "Two jobs since yesterday",
    say: "What the agent did, what came of it and what it cost.",
    button: "Operations",
    groups: [
      {
        name: "Newest first",
        rows: [
          { mark: "done", name: "Job boards", what: "Scored three leads, two above 70", amount: "$0.0061", when: "08:57" },
          { mark: "done", name: "Morgan Lee", what: "Wrote the third reminder", amount: "$0.0018", when: "06:57" },
          {
            mark: "done",
            name: "Priya Shah",
            what: "Priced the migration at 120 hours",
            amount: "$0.0094",
            when: "Yesterday",
          },
        ],
      },
    ],
    band: { label: "Scored three leads", when: "now", mark: "done" },
  },
};

const BY_HAND = "Gmail isn’t connected. Approving records it, and you send it yourself.";

export const LETTERS: Record<LetterKey, Letter> = {
  quote: {
    kind: "Quote",
    short: "Priya",
    name: "Priya Shah",
    about: "Stripe subscription billing migration",
    big: "$11,400",
    to: "To priya@whitecliff.example",
    text: [
      "Hi Priya,",
      "Thanks, that is what I needed. Fixed plans with two add-ons is a clean shape to move, and the Xero export can go at the same time.",
      "The full migration comes to **$11,400**: 120 hours at $95, over four weeks. That covers:",
      ["the plans and add-ons", "a staged retry for failed payments", "an automatic Xero export"],
      "If that works for you, I can start on January 5.",
      "Maya",
    ],
    stage: "send_quote",
    before: {
      title: "Before this",
      items: [
        {
          who: "Priya",
          when: "Dec 19",
          text: [
            "Mostly fixed plans with two usage add-ons. Invoices get exported to Xero once a month by hand, which is honestly part of why we want this fixed.",
          ],
        },
        {
          who: "You",
          when: "Dec 17",
          text: [
            "That is close to exactly the migration I did for a B2B SaaS last year, where cleaning up failed payments cut churn by 40%.",
            "Two things before I can price it properly: how are subscriptions modelled today, and is there anything reading the invoice data downstream?",
          ],
        },
      ],
    },
    notes: [
      {
        title: "When you approve",
        say: "The quote for $11,400 is marked as sent. It stays valid until Jan 22, 2027. The deal moves to Quoted, and a check-in is scheduled in case the client goes quiet.",
      },
      { title: "How it goes", say: BY_HAND },
      {
        title: "Why this letter",
        say: "Priya answered both questions, so the scope is settled. Priced at 120 hours from the last Stripe migration.",
      },
    ],
    band: { label: "Quote for Priya", when: "now", past: true },
  },
  reminder: {
    kind: "Reminder 3",
    short: "Morgan",
    name: "Morgan Lee",
    about: "Billing audit and dunning rebuild, INV-0001",
    big: "$4,750",
    to: "To morgan@halden.example",
    text: [
      "Hi Morgan,",
      "INV-0001 for $4,750 was due on December 10 and is now 14 days overdue. I have written twice and not heard back.",
      "Could you let me know the date it will be paid? If something about the invoice is holding it up, tell me and I will sort it out.",
      "Maya",
    ],
    stage: "send_payment_chase",
    before: {
      title: "Before this",
      items: [
        {
          who: "You",
          when: "Nov 20",
          text: ["That is a clean piece of work and I can scope it tightly. Quote to follow."],
        },
        {
          who: "Morgan",
          when: "Nov 20",
          text: [
            "We run a design agency and our client invoicing is still in spreadsheets. We'd like recurring retainer billing in Stripe. Around $5k budget.",
          ],
        },
      ],
    },
    notes: [
      {
        title: "When you approve",
        say: "A payment reminder for invoice INV-0001 is marked as sent. The invoice is 14 days overdue. If another reminder is needed, it will be firmer.",
      },
      { title: "How it goes", say: BY_HAND },
      {
        title: "Why this letter",
        say: "Two reminders have gone unanswered, so this one asks for a date.",
      },
    ],
    band: { label: "Reminder for Morgan", when: "now" },
  },
  pitch: {
    kind: "Pitch",
    short: "whitecliff_eng",
    name: "whitecliff_eng",
    about: "Stripe Billing migration for a B2B SaaS",
    big: "86",
    of: " of 100",
    to: "To whitecliff_eng",
    text: [
      "Hi,",
      "I moved a SaaS company from a home-made billing system to Stripe last year, plans, proration and failed payments included. Your posting reads like the same job.",
      "I could start with a one-week look at the current setup and a written plan, so you know the cost before committing.",
      "Maya",
    ],
    before: {
      title: "The posting",
      items: [
        {
          who: "Why it fits",
          when: "",
          text: [
            "Migrated a legacy invoicing flow to Stripe Billing, cutting failed-payment churn by 40%",
            "Portfolio lists dunning and proration work explicitly",
          ],
        },
        { who: "Watch for", when: "", text: ["Timeline is tight against 25 hours a week"] },
      ],
    },
    notes: [
      { title: "When you approve", say: "A conversation starts with this pitch, recorded as sent." },
      { title: "How it goes", say: BY_HAND },
      { title: "Found on", say: "Hacker News, Dec 21. It was still open when last checked." },
    ],
    band: { label: "Pitch for whitecliff_eng", when: "now" },
  },
};
