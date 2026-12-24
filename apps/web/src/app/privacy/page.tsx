import type { Metadata } from "next";
import { Clause, Contact, Legal } from "@/components/front/legal";
import { OPERATOR } from "@/lib/operator";

export const metadata: Metadata = {
  title: "Privacy",
  description: "What Clockwork keeps, what it reads in Gmail, who else sees it and how to delete it.",
  alternates: { canonical: "/privacy" },
};

/** What is said here is what the code does. A change to what is stored, sent
 *  to a model or read from Gmail changes this page in the same pull request. */
export default function Privacy() {
  return (
    <Legal
      title="Privacy"
      short="Clockwork keeps what it needs to write your letters, and nothing is sold or used for advertising. You can delete all of it yourself, at once."
    >
      <Clause title="Who runs it">
        <p>
          Clockwork is run by {OPERATOR.name}. For anything on this page, write to <Contact />.
        </p>
        <p>
          When a freelancer uses Clockwork to write to you, or you fill in their form, the freelancer
          decides what happens to your details. Clockwork keeps them on the freelancer&rsquo;s behalf.
        </p>
      </Clause>

      <Clause title="What is kept">
        <ul>
          <li>
            <strong>Your email address,</strong> to sign you in. There is no password. The demo needs no
            address.
          </li>
          <li>
            <strong>Your profile:</strong> your name, rates, skills and past work, as you typed them or as
            you confirmed them after an import from GitHub, your website or a CV you pasted.
          </li>
          <li>
            <strong>Your work:</strong> leads, conversations, quotes, invoices, letters, what you decided on
            each, and what the agent did and why.
          </li>
          <li>
            <strong>Your clients&rsquo; details:</strong> their name, email address and what they wrote to
            you, by your form, by Gmail or added by you.
          </li>
        </ul>
        <p>No card or bank details are asked for. Clockwork takes no payments.</p>
      </Clause>

      <Clause title="Gmail, if you connect it">
        <p>Connecting is your choice, and most of Clockwork works without it. Google asks you to allow two things:</p>
        <ul>
          <li>
            <strong>Writing and sending mail.</strong> Used only for a letter you approved, to the client it
            names.
          </li>
          <li>
            <strong>Reading mail.</strong> Used to find answers to letters Clockwork sent. Every few minutes
            it looks at the sender and a few headers of new mail. It opens only those answers, and saves
            each on its conversation. It doesn&rsquo;t open or keep anything else.
          </li>
        </ul>
        <p>
          The key Google gives us is stored encrypted. Disconnecting in Settings removes it and tells Google
          to cancel it. Answers already saved stay on their conversations until you delete your account.
        </p>
        <p>
          Nobody reads your mail by hand, unless you ask for help with a particular message, or it is needed
          for security or by law. It is never used for advertising or to train a general model.
        </p>
        <p>
          Clockwork&rsquo;s use and transfer of information received from Google APIs adheres to the{" "}
          <a href="https://developers.google.com/terms/api-services-user-data-policy">
            Google API Services User Data Policy
          </a>
          , including the Limited Use requirements.
        </p>
      </Clause>

      <Clause title="Which AI models see what">
        <p>Letters are drafted and leads are scored by models that other companies run. Each gets only what the task needs.</p>
        <ul>
          <li>
            <strong>What a client wrote,</strong> by email or by your form, goes only to Groq, or to hosts on
            OpenRouter that agree not to store it or train on it.
          </li>
          <li>
            <strong>Everything else</strong> can also go to Google&rsquo;s Gemini: your profile, public job
            postings and pitches for them. Clockwork uses its free tier, and Google may use what is sent
            there to improve its products. So don&rsquo;t put anything secret in your profile.
          </li>
        </ul>
        <p>A model can&rsquo;t send, approve, accept or mark anything paid. Only you can.</p>
      </Clause>

      <Clause title="Who else handles it">
        <ul>
          <li>
            <strong>Supabase</strong> stores the database and signs you in. The data is in Mumbai, India.
          </li>
          <li>
            <strong>Vercel</strong> runs the website and the agent, also in Mumbai. Its logs name the
            request, not what was in it, and are gone in about an hour.
          </li>
          <li>
            <strong>Google</strong> delivers our sign-in emails, and your letters if you connect Gmail.
          </li>
          <li>
            <strong>Cloudflare Turnstile</strong> checks that a freelancer&rsquo;s form is filled in by a
            person. It sees the address of that visitor&rsquo;s connection. We keep only a scrambled form of
            it, to limit how often one sender can write, and delete it after a day without use.
          </li>
          <li>
            <strong>Sentry</strong> is told when something breaks: where in the code, and a few internal
            numbers. Never the words, names or addresses involved.
          </li>
        </ul>
        <p>Nobody else gets it, unless the law requires it.</p>
      </Clause>

      <Clause title="Cookies">
        <p>
          One set, to keep you signed in. Your browser also remembers whether you chose light or dark, and a
          letter you were in the middle of editing. There is no tracking and no analytics.
        </p>
      </Clause>

      <Clause title="How long, and deleting it">
        <p>
          Your workspace is kept until you delete it. A demo is the exception: one nobody has opened for 30
          days is deleted, with everything in it. Adding your email keeps it.
        </p>
        <p>
          Settings, Account, Delete account removes the workspace, everything in it and your sign-in, at
          once and for good. It also cancels the Gmail connection. Letters already sent stay in your own
          mailbox and in your client&rsquo;s.
        </p>
      </Clause>

      <Clause title="If a freelancer wrote to you">
        <p>
          Every email sent through a connected Gmail ends with a link that stops them. To see, correct or
          delete what is held about you, ask the freelancer, or write to <Contact />.
        </p>
      </Clause>

      <Clause title="Your rights, and changes">
        <p>
          You can ask for a copy of what is held about you, or to have it corrected or deleted, at{" "}
          <Contact />. If this page changes, the date at its foot does too, and every earlier version is in
          the{" "}
          <a href="https://github.com/iamsiddhesh-dev/clockwork/commits/main/apps/web/src/app/privacy/page.tsx">
            public source code
          </a>
          .
        </p>
      </Clause>
    </Legal>
  );
}
