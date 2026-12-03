/**
 * Jam: the conveyor of `belt`, broken in two. The far half still runs: a box
 * comes out of the hood, rides to the edge of the gap, hesitates, tips over it
 * and falls to the floor, where it rocks once and lies tipped. It clears as
 * the next box goes over, so the loop never piles up and no box ever reaches
 * the near hood. The pointer changes nothing but the bright stroke: it lights
 * the half or the box under it. Left alone, the bright box is the newest one
 * in the open. The slider is the pace of the loop.
 *
 * The pattern: ambient. Every box's pose is a pure function of one world
 * clock, the pointer never feeds back into it (rule 01), and under reduced
 * motion the clock holds its first frame: one box mid-tip, one on the floor.
 *
 * The download-failed figure, drawn with the hairline-create skill. To check it on the
 * skill's bench again, drop the import below (HL is a global there) and turn the
 * `export default { … }` at the end into `hairline({ … })`; see lib/hairline/README.md.
 */
import HL from "@/lib/hairline/kernel.js";

const {
  Cam, circ, clamp, facing, fit, hull, lerp, open, poly, prism, proj, r2, rad, reducedMotion, rings, rrect, run, seg,
  disposer, mk, pointer, put, register, solid,
} = HL;

// The conveyor, shared with its sibling figure `belt`. World units; x runs down the belt, z is up.
const HOOD_D = 24, HOOD_HALF = 16, HOOD_H = 66;          // the hood the belt comes out of: x 0..HOOD_D, y ±HOOD_HALF
const BELT_END = 150, BELT_HALF = 11, BELT_Z = 38;       // the belt runs x HOOD_D..BELT_END, y ±BELT_HALF, its top at BELT_Z
const FRAME_H = 7, BELT_R = 4, BELT_INSET = 2.5;         // the frame's depth, its corner radius, the belt's inset on its top
const LEG_X = [64, 112], LEG_Y = 7, LEG_HALF = 2.5;      // two pairs of legs
const ROLLER_R = 2, ROLLER_STEP = 14, CLEAT_STEP = 13;   // roller ends on the near side, cleats across the belt
const MOUTH_HALF = 13, MOUTH_TOP = 59;                   // the far hood's opening, on its face at x = HOOD_D
const OUT_D = 24, OUT_H = 56;                            // the hood the belt goes into: x BELT_END..BELT_END + OUT_D, lower than the first
const BOX = 16, BOX_H = 13, BOX_R = 2.5, BOX_INSET = 1.4;
const SPEED = 26, X_IN = HOOD_D - BOX / 2;

// The jam. The belt is missing between GAP[0] and GAP[1]; a box tips over the first edge and lands at LAND.
const GAP = [68, 100], LAND = [GAP[0] + 14, 2];
const TIP = 0.8, TIP_TO = 62, FALL = 0.42, HIT = 120, LIE = 110, YAW = 22;   // seconds and degrees: tip to TIP_TO, hit the floor at HIT, lie at LIE
const T_RIDE = (GAP[0] + 1 - X_IN) / SPEED, T_DOWN = T_RIDE + TIP + FALL;
const PERIOD = 3.6, T_CLEAR = PERIOD + T_RIDE + TIP, CLEAR = 0.35, T0 = 100 * PERIOD + T_RIDE + 0.8 * TIP;

/** A box `a` seconds after it left the hood: its centre, pitch and yaw in degrees, scale and state; null once it has cleared. */
function pose(a) {
  const h = BOX_H / 2, lie = (th) => (BOX / 2) * Math.abs(Math.sin(rad(th))) + h * Math.abs(Math.cos(rad(th)));
  if (a < T_RIDE) return { x: X_IN + SPEED * a, y: 0, z: BELT_Z + h, th: 0, yaw: 0, s: 1, say: "rides" };
  // it pivots on the edge, slowly at first: the hesitation
  const tip = (u) => {
    const th = TIP_TO * u ** 3, c = Math.cos(rad(th)), s = Math.sin(rad(th));
    return { x: GAP[0] + c + h * s, y: 0, z: BELT_Z - s + h * c, th, yaw: 0, s: 1, say: "tips" };
  };
  if (a < T_RIDE + TIP) return tip((a - T_RIDE) / TIP);
  if (a < T_DOWN) {
    const u = (a - T_RIDE - TIP) / FALL, p = tip(1);
    return { x: lerp(p.x, LAND[0], u), y: LAND[1] * u, z: lerp(p.z, lie(HIT), u * u), th: lerp(TIP_TO, HIT, u), yaw: YAW * u, s: 1, say: "falls" };
  }
  // on the floor it rocks back once, then shrinks away as the next box goes over
  const d = a - T_DOWN, th = LIE + (HIT - LIE) * Math.exp(-7 * d) * Math.cos(16 * d), s = 1 - clamp((a - T_CLEAR) / CLEAR, 0, 1) ** 2;
  return s > 0.02 ? { x: LAND[0], y: LAND[1], z: lie(th) * s, th, yaw: YAW, s, say: "down" } : null;
}

/** Whether a screen point is inside a convex outline. */
function inside(pts, [x, y]) {
  let s = 0;
  return pts.every((p, i) => {
    const q = pts[(i + 1) % pts.length], c = Math.sign((q[0] - p[0]) * (y - p[1]) - (q[1] - p[1]) * (x - p[0]));
    if (c && s && c !== s) return false;
    s = c || s;
    return true;
  });
}

function mount({ stage, svg, read }, value) {
  const bag = disposer();
  let pace = value, t = T0, ptr = null, said = "";

  // The camera and the fit are `belt`'s, so the two figures show the same machine in the same place.
  const C = Cam(45, 0.5, 1.7), X1 = BELT_END + OUT_D, EYE = Math.SQRT1_2 * Math.sqrt(1 - C.k * C.k);
  fit(C, [[0, -HOOD_HALF, 0], [0, HOOD_HALF, 0], [0, -HOOD_HALF, HOOD_H], [HOOD_D, -HOOD_HALF, HOOD_H], [0, HOOD_HALF, HOOD_H],
    [X1, -HOOD_HALF, 0], [X1, HOOD_HALF, 0], [BELT_END, HOOD_HALF, 0], [X1, -HOOD_HALF, OUT_H]], 200, 166);
  const P = proj(C), front = facing(C);
  const g = mk("g", {}, svg);
  const block = (x0, y0, x1, y1, r, b, z0, z1) => { const el = solid(g), [ring, inner] = rings(x0, y0, x1, y1, r, b); put(el, prism(P, front, ring, b ? inner : null, z0, z1)); return el; };

  /** One half of the belt, x0 to x1 on the legs at lx: legs, frame, roller ends, and a path for its cleats. */
  function half(name, x0, x1, lx) {
    for (const y of [-LEG_Y, LEG_Y]) block(lx - LEG_HALF, y - LEG_HALF, lx + LEG_HALF, y + LEG_HALF, 1.5, 0, 0, BELT_Z - FRAME_H);
    const el = block(x0, -BELT_HALF, x1, BELT_HALF, BELT_R, BELT_INSET, BELT_Z - FRAME_H, BELT_Z);
    let rollers = "";
    for (let x = x0 + 10; x <= x1 - ROLLER_R; x += ROLLER_STEP) rollers += poly(circ(ROLLER_R, 10).map((q) => P(x + q.u, BELT_HALF, BELT_Z - FRAME_H / 2 + q.v)));
    mk("path", { d: rollers, class: "nf lo" }, g);
    const at = hull([x0, x1].flatMap((x) => [-BELT_HALF, BELT_HALF].flatMap((y) => [P(x, y, BELT_Z), P(x, y, BELT_Z - FRAME_H)])));
    return { name, x0, x1, sil: el.sil, at, cleats: mk("path", { class: "nf lo" }, g), key: NaN };
  }
  /** The cleats of one half, `phase` along: the running half's move, the other's stand still. */
  function drawCleats(h, phase) {
    if (phase === h.key) return;
    h.key = phase;
    let d = "";
    for (let x = h.x0 + 1 + phase; x < h.x1 - 1; x += CLEAT_STEP) d += seg(P(x, -BELT_HALF + BELT_INSET, BELT_Z), P(x, BELT_HALF - BELT_INSET, BELT_Z));
    h.cleats.setAttribute("d", d);
  }

  // Far to near: the far hood and its mouth, the running half, the boxes, the stopped half, the near hood.
  block(0, -HOOD_HALF, HOOD_D, HOOD_HALF, 5, 2, 0, HOOD_H);
  mk("path", { d: poly(rrect(-MOUTH_HALF, BELT_Z - FRAME_H, MOUTH_HALF, MOUTH_TOP, 4, 5).map((q) => P(HOOD_D, q.u, q.v))), class: "nf" }, g);
  const first = half("belt 1", HOOD_D, GAP[0], LEG_X[0]);
  const boxes = mk("g", {}, g);
  const pool = [0, 1].map(() => { const el = solid(boxes); el.g.remove(); return { ...el, tape: mk("path", { class: "nf lo" }, el.g), key: "", at: [] }; });
  const second = half("belt 2", GAP[1], BELT_END + 6, LEG_X[1]);
  drawCleats(second, 4);
  block(BELT_END, -HOOD_HALF, X1, HOOD_HALF, 5, 2, 0, OUT_H);

  /** Draws one box in pose p: a carton with a tape seam, cut at the hood's mouth while it comes out. False when none of it is out yet. */
  function drawBox(el, p) {
    const u0 = Math.max(-BOX / 2, HOOD_D - p.x);
    if (BOX / 2 - u0 < 1) return false;
    const key = [p.x, p.y, p.z, p.th, p.s].map(r2).join();
    if (key === el.key) return true;
    el.key = key;
    const b = Math.min(BOX_INSET, (BOX / 2 - u0) * 0.3), [ring, inner] = rings(u0, -BOX / 2, BOX / 2, BOX / 2, BOX_R, b);
    const ct = Math.cos(rad(p.th)), st = Math.sin(rad(p.th)), cw = Math.cos(rad(p.yaw)), sw = Math.sin(rad(p.yaw));
    // a sample of the box, w above its middle: pitched nose down, turned, scaled; f says whether its side faces the eye
    const at = (q, w) => {
      const u = q.u * p.s, v = q.v * p.s, x = u * ct + w * p.s * st, nx = (q.nu || 0) * ct, ny = q.nv || 0;
      return { p: P(p.x + x * cw - v * sw, p.y + x * sw + v * cw, p.z - u * st + w * p.s * ct), f: (nx * cw - ny * sw + nx * sw + ny * cw) * EYE - (q.nu || 0) * st * C.k };
    };
    el.at = hull(ring.flatMap((q) => [at(q, BOX_H / 2).p, at(q, -BOX_H / 2).p]));
    put(el, { sil: poly(el.at), crease: open(run(inner.map((q) => at(q, BOX_H / 2)), (q) => q.f >= -1e-6).map((q) => q.p)) });
    el.tape.setAttribute("d", seg(at({ u: u0, v: 0 }, BOX_H / 2).p, at({ u: BOX / 2 - b, v: 0 }, BOX_H / 2).p));
    return true;
  }

  let order = "";
  function frame() {
    drawCleats(first, r2((SPEED * t) % CLEAT_STEP));
    // The two live boxes, the older first: box k left the hood at k × PERIOD, and the older one is on the floor.
    const kmax = Math.floor(t / PERIOD), live = [];
    for (const k of [kmax - 1, kmax]) {
      const el = pool[k % 2], p = pose(t - k * PERIOD);
      if (p && drawBox(el, p)) { el.say = p.say; live.push(el); } else el.key = "";
    }
    const sig = kmax + ":" + live.length;
    if (sig !== order) { order = sig; boxes.replaceChildren(...live.map((el) => el.g)); }
    // The pointer picks what is under it, nearest first: a box, then the near half, then the far one. It moves nothing.
    const box = ptr && live.slice().reverse().find((el) => inside(el.at, ptr));
    const belt = ptr && !box && [second, first].find((h) => inside(h.at, ptr));
    const bright = box || (belt ? null : live[live.length - 1]);
    for (const el of pool) el.sil.classList.toggle("hi", el === bright);
    for (const h of [first, second]) h.sil.classList.toggle("hi", h === belt);
    const say = box ? `box · ${box.say}` : belt ? belt.name : "rest";
    if (say !== said) read.textContent = said = say;
  }

  // The loop never stops by itself; under reduced motion the clock holds the first frame.
  const B = register(stage, (dt) => {
    const still = reducedMotion();
    if (!still) t += Math.min(dt, 0.05) * pace;
    frame();
    return !still;
  });
  bag.add(B.unregister);
  frame();

  bag.add(pointer(stage, { move: (p) => { ptr = p; B.wake(); }, leave: () => { ptr = null; B.wake(); } }));
  bag.add(() => svg.replaceChildren());

  return { set: (v) => { pace = v; B.wake(); }, destroy: bag.dispose };
}

export default {
  name: "jam",
  means: "A conveyor broken in two keeps running: each box rides to the edge of the gap, tips over and falls. The pointer only lights a part.",
  rules: [1, 4, 5, 6, 7, 9],
  range: [0.6, 1, 1.6],
  tour: [[151, 134], [179, 139], [191, 201], [246, 181], null],
  mount,
};
