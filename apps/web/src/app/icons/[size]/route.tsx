import { appIcon } from "../../app-icon";

/** The sizes the manifest and favicon.ico are made from. */
const SIZES = ["48", "192", "512"];

export const dynamicParams = false;

export function generateStaticParams() {
  return SIZES.map((size) => ({ size }));
}

export async function GET(_: Request, props: RouteContext<"/icons/[size]">) {
  const { size } = await props.params;
  return appIcon(Number(size));
}
