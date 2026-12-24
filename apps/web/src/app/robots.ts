import type { MetadataRoute } from "next";

/** One freelancer's form and a client's opt-out link are not for search
 *  engines. Everything else is behind the sign-in anyway. */
export default function robots(): MetadataRoute.Robots {
  return { rules: { userAgent: "*", allow: "/", disallow: ["/intake/", "/stop/"] } };
}
