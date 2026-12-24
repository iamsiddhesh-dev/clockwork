import type { Metadata, Viewport } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import localFont from "next/font/local";
import { AppShell } from "@/components/shell/app-shell";
import { BEFORE_PAINT } from "@/components/shell/look";
import "./globals.css";

const geist = Geist({ variable: "--font-geist", subsets: ["latin"] });

// The square cut of the serif is not on Google Fonts. It comes from the geist
// package (SIL Open Font License), and the letters of most titles are cut out
// into a file less than half the size, because every page waits for it:
//   pyftsubset GeistSerif-Square.woff2 --flavor=woff2 --unicodes=<LATIN>
const geistSerif = localFont({
  src: "../fonts/geist-serif-square-latin.woff2",
  variable: "--font-geist-serif",
  weight: "400",
  adjustFontFallback: "Times New Roman",
  // The same letters as the --unicodes above.
  declarations: [
    {
      prop: "unicode-range",
      value:
        "U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+2000-206F,U+20AC,U+20B9,U+2122,U+2212",
    },
  ],
});

// The whole of it, fetched only by a page with a name the first one can't set.
const geistSerifRest = localFont({
  src: "../../node_modules/geist/dist/fonts/geist-serif/GeistSerif-Square.woff2",
  variable: "--font-geist-serif-rest",
  weight: "400",
  preload: false,
  adjustFontFallback: false,
  declarations: [
    { prop: "unicode-range", value: "U+0100-0130,U+0132-0151,U+0154-02BA,U+1E00-1EFF,U+20A0-20AB,U+20AD-20B8,U+20BA-20C0" },
  ],
});

// Only for code inside a message, so never worth waiting for.
const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
  weight: ["400"],
  preload: false,
});

/**
 * The site's own public address, for absolute link-preview URLs. A share
 * card with a relative image path shows no image at all on most platforms.
 * Vercel exposes the production domain at build time; locally there is
 * nothing to share, so localhost is fine.
 */
const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL
  ? process.env.NEXT_PUBLIC_SITE_URL
  : process.env.VERCEL_PROJECT_PRODUCTION_URL
    ? `https://${process.env.VERCEL_PROJECT_PRODUCTION_URL}`
    : "http://localhost:3000";

const TITLE = "Clockwork — runs on your yes";
const DESCRIPTION =
  "An autonomous agent for freelancers. It finds real work, scores it against your profile, drafts pitches and quotes, invoices, and chases payment — and nothing is sent until you approve it.";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  // Pages set their own short title ("Today") and this frames it,
  // so a row of open tabs says which screen each one is.
  title: { default: TITLE, template: "%s · Clockwork" },
  description: DESCRIPTION,
  applicationName: "Clockwork",
  openGraph: {
    type: "website",
    siteName: "Clockwork",
    title: TITLE,
    description: DESCRIPTION,
    url: "/",
  },
  twitter: {
    card: "summary_large_image",
    title: TITLE,
    description: DESCRIPTION,
  },
};

export const viewport: Viewport = {
  // The browser's own bar carries on from the band.
  themeColor: "#d04800",
  colorScheme: "light dark",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      // Changed before the first paint for someone who picked dark.
      data-theme="light"
      // The front page scrolls smoothly to its parts; going to another page
      // must not.
      data-scroll-behavior="smooth"
      className={`${geist.variable} ${geistSerif.variable} ${geistSerifRest.variable} ${geistMono.variable}`}
      suppressHydrationWarning
    >
      <head>
        <script dangerouslySetInnerHTML={{ __html: BEFORE_PAINT }} />
      </head>
      <body>
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
