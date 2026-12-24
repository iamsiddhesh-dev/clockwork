import type { Metadata } from "next";
import Link from "next/link";
import { Clause, Contact, Legal } from "@/components/front/legal";
import { OPERATOR } from "@/lib/operator";

export const metadata: Metadata = {
  title: "Terms",
  description: "What you can expect from Clockwork, and what it expects from you.",
  alternates: { canonical: "/terms" },
};

export default function Terms() {
  return (
    <Legal
      title="Terms"
      short="Clockwork is free and comes as it is. It drafts, you decide, and what you approve is yours."
    >
      <Clause title="The agreement">
        <p>
          Clockwork is run by {OPERATOR.name}. By signing in or starting the demo you agree to these terms.
          If you don&rsquo;t agree, please don&rsquo;t use it. You must be old enough to make a contract
          where you live.
        </p>
      </Clause>

      <Clause title="What it does">
        <p>
          Clockwork finds job postings, scores them against your work, and drafts pitches, replies, quotes,
          invoices and reminders. Nothing is sent to a client until you approve it, and you can take an
          approval back for ten seconds.
        </p>
        <p>
          It isn&rsquo;t a lawyer, an accountant or a bank. It takes no payments and doesn&rsquo;t check
          whether you were paid.
        </p>
      </Clause>

      <Clause title="What you approve is yours">
        <p>
          Drafts are written by AI models and can be wrong. Read each one. Once you approve it, it is your
          letter: you are responsible for what it says, for its prices and dates, and for keeping what it
          promises.
        </p>
        <p>What you put in, and the letters made from it, belong to you.</p>
      </Clause>

      <Clause title="Fair use">
        <ul>
          <li>Write only to people you have a fair reason to write to, and follow the law on email where they live.</li>
          <li>Don&rsquo;t send spam, or write to someone who asked you to stop.</li>
          <li>Only add what you have a right to share, your clients&rsquo; details included.</li>
          <li>Don&rsquo;t break in, overload it, or get around its limits.</li>
        </ul>
        <p>An account that does these things can be closed.</p>
      </Clause>

      <Clause title="Free, and as it is">
        <p>
          There is no charge. Clockwork runs on free allowances of other companies, so it can be slow, wait
          for a day, lose a feature or stop altogether. There is no promise that it is always available or
          free of mistakes.
        </p>
        <p>
          As far as the law allows, {OPERATOR.name} isn&rsquo;t liable for losses from using it, such as lost
          work, a missed payment or a letter that shouldn&rsquo;t have gone. Nothing here limits a right the
          law gives you that can&rsquo;t be limited.
        </p>
      </Clause>

      <Clause title="Leaving">
        <p>
          You can delete your account in Settings at any time, which removes everything in it. What is kept
          until then is on the <Link href="/privacy">privacy page</Link>.
        </p>
      </Clause>

      <Clause title="Source code, and changes">
        <p>
          The code is{" "}
          <a href="https://github.com/iamsiddhesh-dev/clockwork">public, under the MIT license</a>, and that
          license covers your use of the code. These terms cover this website.
        </p>
        <p>
          If they change, the date at the foot does too. Using Clockwork after that means you accept the
          change. Questions go to <Contact />.
        </p>
      </Clause>
    </Legal>
  );
}
