import { ImageResponse } from "next/og";
import { BrandMark } from "./brand-mark";

/** The mark on white, as a square picture: the home screen and the app
 *  manifest want a PNG, drawn here so there is no second drawing to keep. */
export function appIcon(size: number) {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          background: "#fff",
        }}
      >
        {/* Inside the circle a phone may cut an icon to. */}
        <BrandMark size={Math.round(size * 0.64)} />
      </div>
    ),
    { width: size, height: size },
  );
}
