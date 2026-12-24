/** The mark, in a 64 by 64 box: a clock that runs all the way round but for one
 *  gap, where the diamond, your move, sits. Every drawing of it uses these, so
 *  the page, the tab, the home screen and the share card show one logo.
 *  app/icon.svg is a file and repeats them. */
export const RING = { d: "M46.85 12.3A24.7 24.7 0 1 0 46.85 51.7", width: 7.6 };
export const HANDS = { d: "M31 17.5v14.5h11.5", width: 6 };
export const DIAMOND = "M54 22.5l9.5 9.5-9.5 9.5-9.5-9.5z";
/** The same two colours as --ink and --or (globals.css), for drawings that have
 *  no CSS. */
export const INK = "#101114";
export const ORANGE = "#d04800";
