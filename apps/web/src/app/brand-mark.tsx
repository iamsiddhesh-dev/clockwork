import { DIAMOND, HANDS, INK, ORANGE, RING } from "@/lib/mark";

/** The mark as self-contained SVG, for the generated images (icons, link
 *  preview), which are drawn outside the page and have none of its CSS. */
export function BrandMark({ size, ink = INK, diamond = ORANGE }: { size: number; ink?: string; diamond?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 64 64">
      <path d={RING.d} fill="none" stroke={ink} strokeWidth={RING.width} />
      <path d={HANDS.d} fill="none" stroke={ink} strokeWidth={HANDS.width} />
      <path d={DIAMOND} fill={diamond} />
    </svg>
  );
}
