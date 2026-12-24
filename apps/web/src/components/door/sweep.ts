/** The orange panel outside the app becomes the band inside it: the door notes
 *  where it stood as it is taken away, and the frame grows the band from there. */

let left: { box: DOMRect; at: number } | null = null;

/** Longer than this and the two were not one move. */
const FRESH_MS = 600;

export function leaveFrom(element: Element) {
  left = { box: element.getBoundingClientRect(), at: performance.now() };
}

/** Only what is on screen: a panel below the fold starts at its edge. */
function seen(box: DOMRect) {
  const left = Math.max(0, box.left);
  const top = Math.max(0, Math.min(box.top, innerHeight - 1));
  return {
    left,
    top,
    width: Math.min(innerWidth, box.right) - left,
    height: Math.max(1, Math.min(innerHeight, box.bottom) - top),
  };
}

export function arriveAt(element: Element) {
  const was = left;
  left = null;
  if (!was || performance.now() - was.at > FRESH_MS) return;
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const from = seen(was.box);
  const to = seen(element.getBoundingClientRect());
  if (!to.width || !from.width) return;

  const sheet = document.createElement("div");
  sheet.className = "sweep";
  Object.assign(sheet.style, {
    left: `${to.left}px`,
    top: `${to.top}px`,
    width: `${to.width}px`,
    height: `${to.height}px`,
  });
  document.body.append(sheet);
  const start = `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${from.width / to.width}, ${from.height / to.height})`;
  sheet.animate([{ transform: start }, { transform: "none" }], {
    duration: 640,
    easing: "cubic-bezier(.6,0,.1,1)",
  }).onfinish = () => {
    sheet.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 200, fill: "forwards" }).onfinish = () =>
      sheet.remove();
  };
}
