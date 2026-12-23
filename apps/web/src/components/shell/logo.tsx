/** The mark: a clock that runs all the way round but for one gap, where the
 *  diamond, your move, sits. The hand points at it. `.logo[data-whole]`
 *  closes the gap (globals.css). */
export function Mark({ size = 27 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 64 64" fill="none" stroke="currentColor" aria-hidden="true">
      <path d="M46.85 12.3A24.7 24.7 0 1 0 46.85 51.7" strokeWidth="7.6" />
      <path className="logo-gap" pathLength="1" d="M46.85 12.3A24.7 24.7 0 0 1 46.85 51.7" strokeWidth="7.6" />
      <path className="logo-hand" d="M31 17.5v14.5h11.5" strokeWidth="6" />
      <path className="logo-move" d="M54 22.5l9.5 9.5-9.5 9.5-9.5-9.5z" fill="var(--or)" stroke="none" />
    </svg>
  );
}
