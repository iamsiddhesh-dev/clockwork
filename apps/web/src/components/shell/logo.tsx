import { DIAMOND, HANDS, RING } from "@/lib/mark";

/** The mark on a page, in the colour of the text beside it. */
export function Mark({ size = 27 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" fill="none" stroke="currentColor" aria-hidden="true">
      <path d={RING.d} strokeWidth={RING.width} />
      <path d={HANDS.d} strokeWidth={HANDS.width} />
      <path d={DIAMOND} fill="var(--or)" stroke="none" />
    </svg>
  );
}
