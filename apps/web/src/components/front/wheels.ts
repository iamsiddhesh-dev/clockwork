import { between } from "./motion";

/** The movement's wheels. Each is drawn once and after that only turned, which
 *  the graphics card does by itself. A wheel's angle is worked out from the one
 *  before it, so the teeth stay in mesh at any speed. */

const TURN = Math.PI * 2;
const SVG = "http://www.w3.org/2000/svg";

/** line: not real yet. solid: done. you: the dial only a person can turn. */
export type Look = "line" | "solid" | "you";
/** `to` is the direction of the next wheel's centre, in radians. */
export type Spec = { teeth: number; look: Look; to?: number };
export type Wheel = { teeth: number; to: number; r: number; x: number; y: number; element: SVGSVGElement };
export type Train = {
  wheels: Wheel[];
  /** Turns all of them, by how far the rims have travelled in pixels. */
  turn: (travelled: number) => void;
};

/** One tooth's width along the rim is this many modules. */
export const PITCH = Math.PI;

const point = (r: number, a: number) => `${(Math.cos(a) * r).toFixed(2)} ${(Math.sin(a) * r).toFixed(2)}`;

/** A watch wheel's outline, centred on 0: pointed teeth, a thin rim, arms that
 *  narrow outwards. `m` is the module: the diameter over the number of teeth. */
function outline(teeth: number, m: number, arms: number) {
  const r = (teeth * m) / 2;
  const step = TURN / teeth;
  let d = "";
  for (let i = 0; i < teeth; i++) {
    const a = i * step;
    d += `${i ? "L" : "M"}${point(r - m * 1.25, a - step * 0.27)}`;
    d += `L${point(r - m * 0.1, a - step * 0.235)}`;
    d += `Q${point(r + m * 0.72, a - step * 0.2)} ${point(r + m, a - step * 0.035)}`;
    d += `L${point(r + m, a + step * 0.035)}`;
    d += `Q${point(r + m * 0.72, a + step * 0.2)} ${point(r - m * 0.1, a + step * 0.235)}`;
    d += `L${point(r - m * 1.25, a + step * 0.27)}`;
  }
  d += "Z";

  const hub = Math.max(r * 0.23, m * 4);
  const rim = r - m * 1.25 - Math.max(r * 0.085, m * 1.6);
  for (let i = 0; i < arms; i++) {
    const a = (i * TURN) / arms;
    const b = a + TURN / arms;
    const inner = Math.asin((r * 0.046) / hub);
    const outer = Math.asin((r * 0.03) / rim);
    d += `M${point(hub, a + inner)}L${point(rim, a + outer)}A${rim} ${rim} 0 0 1 ${point(rim, b - outer)}`;
    d += `L${point(hub, b - inner)}A${hub} ${hub} 0 0 0 ${point(hub, a + inner)}Z`;
  }
  return { d, r, hub, rim };
}

export function drawWheel(teeth: number, m: number, look: Look): SVGSVGElement {
  const { d, r, hub, rim } = outline(teeth, m, look === "you" ? 0 : 5);
  const half = r + m * 1.6;
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("viewBox", `${-half} ${-half} ${half * 2} ${half * 2}`);
  svg.setAttribute("class", `f-wheel f-${look}`);
  svg.style.cssText = `width:${half * 2}px;height:${half * 2}px;margin:${-half}px 0 0 ${-half}px`;

  let detail = "";
  if (look === "you") {
    for (let i = 0; i < 60; i++) {
      const a = (i * TURN) / 60;
      detail += `<path class="${i % 5 ? "f-tick" : "f-tick f-five"}" d="M${point(r * (i % 5 ? 0.84 : 0.8), a)}L${point(r * 0.88, a)}"/>`;
    }
  } else {
    detail = `<circle class="f-ring" r="${(rim + r - m * 1.25) / 2}"/><circle class="f-ring" r="${hub * 0.74}"/><circle class="f-jewel" r="${Math.max(3.5, r * 0.05)}"/>`;
  }
  svg.innerHTML = `<path class="f-body" fill-rule="evenodd" d="${d}"/>${detail}`;
  return svg;
}

/** Puts wheels in mesh into a box, the first one's centre at x, y. */
export function layTrain(box: Element, specs: Spec[], m: number, x: number, y: number): Train {
  const wheels = specs.map(({ teeth, look, to = 0 }): Wheel => {
    return { teeth, to, r: (teeth * m) / 2, x: 0, y: 0, element: drawWheel(teeth, m, look) };
  });
  wheels.forEach((wheel, i) => {
    const before = wheels[i - 1];
    if (before) {
      x = before.x + Math.cos(before.to) * (before.r + wheel.r);
      y = before.y + Math.sin(before.to) * (before.r + wheel.r);
    }
    wheel.x = x;
    wheel.y = y;
    wheel.element.style.left = `${x}px`;
    wheel.element.style.top = `${y}px`;
  });
  // The first wheel lies on top of the next.
  box.replaceChildren(...wheels.map((wheel) => wheel.element).reverse());

  function turn(travelled: number) {
    let angle = 0;
    wheels.forEach((wheel, i) => {
      const before = wheels[i - 1];
      angle = before
        ? before.to + Math.PI - (Math.PI - before.teeth * (before.to - angle)) / wheel.teeth
        : -travelled / wheel.r;
      wheel.element.style.transform = `rotate(${angle}rad)`;
    });
  }
  turn(0);
  return { wheels, turn };
}

/** The hairspring on the dial, wound from `inner` out to `outer`. */
export function spring(inner: number, outer: number): string {
  let d = "";
  for (let i = 0; i <= 220; i++) {
    const k = i / 220;
    d += `${i ? "L" : "M"}${point(inner + (outer - inner) * k, k * TURN * 3.25)}`;
  }
  return d;
}

/** Tooth counts and heights for the five wheels of the first screen, whose
 *  centres are `apart` pixels from each other: the tallest set that fits. */
export function fitMovement(apart: number, m: number, height: number) {
  const SETS = [
    [62, 86, 60, 84, 62],
    [62, 82, 60, 80, 62],
    [62, 78, 60, 76, 62],
    [62, 74, 61, 72, 62],
    [62, 70, 62, 70, 62],
    [62, 67, 62, 67, 62],
  ];
  const place = (teeth: number[]) => {
    const y = [0];
    for (let i = 0; i < 4; i++) {
      const reach = ((teeth[i] + teeth[i + 1]) * m) / 2;
      const drop = Math.sqrt(Math.max(0, reach * reach - apart * apart));
      y.push(y[i] + (i % 2 ? drop : -drop));
    }
    const top = Math.min(...y.map((at, i) => at - (teeth[i] * m) / 2 - m));
    const foot = Math.max(...y.map((at, i) => at + (teeth[i] * m) / 2 + m));
    return { teeth, y, foot, tall: foot - top };
  };
  const placed = SETS.map(place);
  return placed.find((set) => set.tall <= height) ?? placed[placed.length - 1];
}

export const fontFor = (size: number, share: number, low: number, high: number) =>
  `${between(size * share, low, high)}px`;
