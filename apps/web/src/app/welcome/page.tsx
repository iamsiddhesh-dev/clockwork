import type { Metadata, Viewport } from "next";
import Link from "next/link";
import { Bar } from "@/components/front/bar";
import { Foot } from "@/components/front/foot";
import { Gap } from "@/components/front/gap";
import { Letters } from "@/components/front/letters";
import { Month } from "@/components/front/month";
import { Movement } from "@/components/front/movement";
import { Product } from "@/components/front/product";
import { Questions } from "@/components/front/questions";
import { Lines, Rise } from "@/components/front/rise";
import { TryDemo } from "@/components/front/try-demo";
import { Turning } from "@/components/front/turning";
import "@/components/front/front.css";

const TITLE = "Clockwork: the business side of freelancing, run on your yes";
const DESCRIPTION =
  "Clockwork writes your pitches, quotes, invoices and reminders. Nothing reaches a client until you approve it.";

export const metadata: Metadata = {
  title: { absolute: TITLE },
  description: DESCRIPTION,
  alternates: { canonical: "/" },
  openGraph: { type: "website", siteName: "Clockwork", title: TITLE, description: DESCRIPTION, url: "/" },
  twitter: { card: "summary_large_image", title: TITLE, description: DESCRIPTION },
};

// White at the top here, not the app's orange band.
export const viewport: Viewport = { themeColor: "#ffffff" };

/** The front page, for whoever is not signed in. proxy.ts shows it at "/". */
export default function Welcome() {
  return (
    <div className="front" id="top">
      <Bar />
      <main>
        <section className="f-hero">
          <div className="f-wrap">
            <h1 className="f-h1">
              <Lines lines={["The business side of freelancing,", "run on your yes."]} />
            </h1>
            <div className="f-under">
              <p>
                Clockwork writes your pitches, quotes, invoices and reminders. Nothing reaches a client
                until you approve it.
              </p>
              <div className="f-go" id="start">
                <TryDemo className="btn yes f-big" />
                <a className="btn f-big" href="#letters">
                  See a job run
                </a>
              </div>
            </div>
            <Movement />
          </div>
        </section>

        <section className="f-part" id="letters">
          <div className="f-wrap">
            <Head lines={["One job, five letters,", "five yeses"]}>
              From the first pitch to the money in your account. It writes each letter when it is due. You
              read it and decide.
            </Head>
            <Letters />
          </div>
        </section>

        <section className="f-part f-night" id="product">
          <div className="f-wrap">
            <Head lines={["Open it and see", "only what needs you"]}>
              This is the product itself, with a sample workspace in it. Open a letter, approve it, take it
              back.
            </Head>
            <Product />
          </div>
        </section>

        <section className="f-part f-dates" id="dates">
          <div className="f-wrap">
            <Head lines={["It keeps the dates,", "so you don’t have to"]}>
              It looks again on the day an answer or a payment is due. If nothing came, the next letter is
              written and waits for you. Drag through the month.
            </Head>
          </div>
          <Month />
        </section>

        <section className="f-part f-night f-yours">
          <div className="f-wrap">
            <Head lines={["Nothing turns", "without you"]}>
              The agent has no way to do these three things, so nothing a client writes can talk it into
              them. Put the wheel in yourself.
            </Head>
          </div>
          <Gap />
        </section>

        <section className="f-part" id="questions">
          <div className="f-wrap">
            <Head lines={["Questions,", "answered"]}>Most of the answers are something you can try.</Head>
            <Questions />
          </div>
        </section>

        <section className="f-last">
          <Turning />
          <div className="f-wrap">
            <Rise className="f-h1" lines={["Go and do the work.", "It will ask when", "it needs you."]} />
            <p>The demo opens a workspace already in use. No email needed.</p>
            <div className="f-go">
              <TryDemo className="btn f-big f-white" />
              <Link className="btn f-big f-clear" href="/signin">
                Sign in
              </Link>
            </div>
          </div>
        </section>
      </main>
      <Foot />
    </div>
  );
}

function Head({ lines, children }: { lines: string[]; children: React.ReactNode }) {
  return (
    <div className="f-head">
      <Rise lines={lines} />
      <p>{children}</p>
    </div>
  );
}
