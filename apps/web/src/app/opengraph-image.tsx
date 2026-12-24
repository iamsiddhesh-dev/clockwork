import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { ImageResponse } from "next/og";
import { BrandMark } from "./brand-mark";

// The card shown when the link is pasted into Slack, X or a chat.
export const alt = "Clockwork. Runs on your yes.";
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default async function OpengraphImage() {
  // The app's two faces, cut to what a card needs: these images cannot read woff2.
  const [serif, sans] = await Promise.all(
    ["geist-serif-square-card.ttf", "geist-card.ttf"].map((file) =>
      readFile(join(process.cwd(), "src/fonts", file)),
    ),
  );
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          padding: "72px 80px",
          background: "#d04800",
          color: "#ffffff",
          fontFamily: "Sans",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 22 }}>
          <BrandMark size={84} ink="#fff" diamond="#fff" />
          <div style={{ fontFamily: "Serif", fontSize: 64, letterSpacing: "-0.025em" }}>Clockwork</div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 24 }}>
          <div style={{ fontFamily: "Serif", fontSize: 108, lineHeight: 1.04, letterSpacing: "-0.03em" }}>
            Runs on your yes.
          </div>
          <div style={{ fontSize: 30, maxWidth: 980, lineHeight: 1.35 }}>
            Finds work, writes pitches, quotes and invoices, and chases payment. Nothing is sent
            until you approve it.
          </div>
        </div>
      </div>
    ),
    {
      ...size,
      fonts: [
        { name: "Serif", data: serif, weight: 400, style: "normal" },
        { name: "Sans", data: sans, weight: 400, style: "normal" },
      ],
    },
  );
}
