import type { MetadataRoute } from "next";
import { ORANGE } from "@/lib/mark";

export default function manifest(): MetadataRoute.Manifest {
  return {
    name: "Clockwork",
    short_name: "Clockwork",
    description: "The business half of freelancing. Nothing is sent until you approve it.",
    start_url: "/",
    display: "standalone",
    background_color: "#ffffff",
    theme_color: ORANGE,
    icons: [
      { src: "/icons/192", sizes: "192x192", type: "image/png" },
      { src: "/icons/512", sizes: "512x512", type: "image/png" },
      { src: "/icons/512", sizes: "512x512", type: "image/png", purpose: "maskable" },
    ],
  };
}
