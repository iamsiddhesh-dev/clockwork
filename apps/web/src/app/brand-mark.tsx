/**
 * The mark as plain, self-contained SVG, for the generated images (home-screen
 * icon, link preview), which are drawn outside the page and have none of its
 * CSS. White on the band's orange. Same drawing as components/shell/logo.tsx.
 */
export function BrandMark({ size }: { size: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 64 64">
      <path d="M46.85 12.3A24.7 24.7 0 1 0 46.85 51.7" fill="none" stroke="#fff" strokeWidth="7.6" />
      <path d="M31 17.5v14.5h11.5" fill="none" stroke="#fff" strokeWidth="6" />
      <path d="M54 22.5l9.5 9.5-9.5 9.5-9.5-9.5z" fill="#fff" />
    </svg>
  );
}
