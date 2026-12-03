/**
 * Belt: a conveyor runs between two hoods. Boxes come out of the far one's mouth,
 * ride the belt and go into the back of the near one, at one steady pace that
 * never stops. The pointer only highlights: the box nearest it takes the bright
 * stroke, or the hood it is on, and the read-out names it. At rest the bright
 * box is the one furthest along the belt that is still in the open. The slider
 * is the belt's pace.
 *
 * The pattern: an ambient loop with a pick. Every box's pose is a pure function
 * of one world clock that the pointer never touches, so picking a moving box
 * cannot feed back into the motion (rule 01); the hoods are picked by their
 * outlines, which never move.
 *
 * Home's first-download figure, drawn with the hairline-create skill. To check it on the
 * skill's bench again, drop the import below (HL is a global there) and turn the
 * `export default { … }` at the end into `hairline({ … })`; see lib/hairline/README.md.
 */
import HL from "@/lib/hairline/kernel.js";

const {
  Cam, circ, facing, fit, hull, poly, prism, proj, r2, reducedMotion, ringAt, rings, rrect, seg,
  disposer, mk, pointer, put, register, solid,
} = HL;

// The conveyor, shared with its sibling figure `jam`. World units; x runs down the belt, z is up.
const HOOD_D = 24, HOOD_HALF = 16, HOOD_H = 66;          // the hood the belt comes out of: x 0..HOOD_D, y ±HOOD_HALF
const BELT_END = 150, BELT_HALF = 11, BELT_Z = 38;       // the belt runs x HOOD_D..BELT_END, y ±BELT_HALF, its top at BELT_Z
const FRAME_H = 7, BELT_R = 4, BELT_INSET = 2.5;         // the frame's depth, its corner radius, the belt's inset on its top
const LEG_X = [64, 112], LEG_Y = 7, LEG_HALF = 2.5;      // two pairs of legs
const ROLLER_R = 2, ROLLER_STEP = 14, CLEAT_STEP = 13;   // roller ends on the near side, cleats across the belt
const MOUTH_HALF = 13, MOUTH_TOP = 59;                   // the far hood's opening, on its face at x = HOOD_D
const OUT_D = 24, OUT_H = 56;                            // the hood the belt goes into: x BELT_END..BELT_END + OUT_D, lower than the first
const BOX = 16, BOX_H = 13, BOX_R = 2.5, BOX_INSET = 1.4;
// The clock, in seconds of world time: a box every TAU, SPEED units a second along the belt. The slider's pace multiplies it.
const SPEED = 26, TAU = 1.6, X_IN = HOOD_D - BOX / 2, X_GONE = BELT_END + BOX / 2 + 2, T_BELT = (X_GONE - X_IN) / SPEED;
/** A box is in the open, and can be picked or lit, until it starts to pass behind the near hood. */
const X_OPEN = BELT_END - 20, POOL = 6, REACH = 60, STICK = 8, ON_BOX = 13, T0 = 100 * TAU + 0.9;
const HOODS = ["hood in", "hood out"];
/** Whether screen point p is inside the closed polygon. */
const inside = (p, poly) => poly.reduce((odd, a, i) => {
  const b = poly[(i + 1) % poly.length];
  return (a[1] > p[1]) !== (b[1] > p[1]) && p[0] < a[0] + ((p[1] - a[1]) * (b[0] - a[0])) / (b[1] - a[1]) ? !odd : odd;
}, false);

function mount({ stage, svg, read }, value) {
  const bag = disposer();
  let pace = value, t = T0, ptr = null, picked = -1, said = "";

  const C = Cam(45, 0.5, 1.7), X1 = BELT_END + OUT_D;
  fit(C, [[0, -HOOD_HALF, 0], [0, HOOD_HALF, 0], [0, -HOOD_HALF, HOOD_H], [HOOD_D, -HOOD_HALF, HOOD_H], [0, HOOD_HALF, HOOD_H],
    [X1, -HOOD_HALF, 0], [X1, HOOD_HALF, 0], [BELT_END, HOOD_HALF, 0], [X1, -HOOD_HALF, OUT_H]], 200, 166);
  const P = proj(C), front = facing(C);
  const g = mk("g", {}, svg);
  /** A standing solid; it gives back its silhouette's element and its outline on screen, which never moves. */
  const block = (x0, y0, x1, y1, r, b, z0, z1) => {
    const [ring, inner] = rings(x0, y0, x1, y1, r, b), el = solid(g);
    put(el, prism(P, front, ring, b ? inner : null, z0, z1));
    return { sil: el.sil, outline: hull(ringAt(P, ring, z0).concat(ringAt(P, ring, z1))) };
  };

  // Far to near: the far hood and its mouth, the legs, the frame with its roller ends, the cleats, the boxes, the near hood.
  const hoods = [block(0, -HOOD_HALF, HOOD_D, HOOD_HALF, 5, 2, 0, HOOD_H)];
  mk("path", { d: poly(rrect(-MOUTH_HALF, BELT_Z - FRAME_H, MOUTH_HALF, MOUTH_TOP, 4, 5).map((q) => P(HOOD_D, q.u, q.v))), class: "nf" }, g);
  for (const x of LEG_X) for (const y of [-LEG_Y, LEG_Y]) block(x - LEG_HALF, y - LEG_HALF, x + LEG_HALF, y + LEG_HALF, 1.5, 0, 0, BELT_Z - FRAME_H);
  block(HOOD_D, -BELT_HALF, BELT_END + 6, BELT_HALF, BELT_R, BELT_INSET, BELT_Z - FRAME_H, BELT_Z);
  let rollers = "";
  for (let x = HOOD_D + 10; x <= BELT_END - ROLLER_R; x += ROLLER_STEP) rollers += poly(circ(ROLLER_R, 10).map((q) => P(x + q.u, BELT_HALF, BELT_Z - FRAME_H / 2 + q.v)));
  mk("path", { d: rollers, class: "nf lo" }, g);
  const cleats = mk("path", { class: "nf lo" }, g);
  const boxes = mk("g", {}, g);
  const pool = [];
  for (let i = 0; i < POOL; i++) {
    const el = solid(boxes);
    pool.push({ ...el, tape: mk("path", { class: "nf lo" }, el.g), key: "", on: false });
    el.g.remove();
  }
  // The near hood is painted last: the belt and each box pass behind it and end inside it, so nothing pops out of sight.
  hoods.push(block(BELT_END, -HOOD_HALF, X1, HOOD_HALF, 5, 2, 0, OUT_H));

  /** Draws one box at x: a carton with a tape seam, cut at the far hood's mouth so it comes out of it. False when none of it is out yet. */
  function drawBox(el, x) {
    const x1 = x + BOX / 2, x0 = Math.max(x - BOX / 2, HOOD_D);
    if (x1 - x0 < 1) return false;
    const key = r2(x);
    if (key === el.key) return true;
    el.key = key;
    const b = Math.min(BOX_INSET, (x1 - x0) * 0.3);
    const [ring, inner] = rings(x0, -BOX / 2, x1, BOX / 2, BOX_R, b);
    put(el, prism(P, front, ring, inner, BELT_Z, BELT_Z + BOX_H));
    el.tape.setAttribute("d", seg(P(x0, 0, BELT_Z + BOX_H), P(x1 - b, 0, BELT_Z + BOX_H)));
    return true;
  }

  let order = "", cleatKey = NaN;
  function frame() {
    const phase = r2((SPEED * t) % CLEAT_STEP);
    if (phase !== cleatKey) {
      cleatKey = phase;
      let d = "";
      for (let x = HOOD_D + 1 + phase; x < BELT_END + 2; x += CLEAT_STEP) d += seg(P(x, -BELT_HALF + BELT_INSET, BELT_Z), P(x, BELT_HALF - BELT_INSET, BELT_Z));
      cleats.setAttribute("d", d);
    }
    // Every live box, oldest (furthest along) first. Box k left the far hood at k × TAU.
    const kmax = Math.floor(t / TAU), live = [];
    let lead = -1, best = -1, bestD = Infinity, curD = Infinity;
    for (let k = kmax - POOL + 1; k <= kmax; k++) {
      const el = pool[k % POOL], x = X_IN + SPEED * (t - k * TAU);
      if (x > X_GONE || !drawBox(el, x)) { if (el.on) { el.g.remove(); el.on = false; el.key = ""; } continue; }
      el.on = true;
      live.push(k);
      if (x > X_OPEN) continue;
      if (lead < 0) lead = k;
      if (ptr) {
        const c = P(x, 0, BELT_Z + BOX_H / 2), d = Math.hypot(c[0] - ptr[0], c[1] - ptr[1]);
        if (d < bestD) { bestD = d; best = k; }
        if (k === picked) curD = d;
      }
    }
    // The nearest box within reach; the one already picked is kept until another is clearly nearer, so the bright never chatters.
    // A hood takes the bright when the pointer is on it and not right on a box; the near hood is in front, so it is asked first.
    if (!ptr) picked = -1;
    else if (!(curD <= REACH && curD <= bestD + STICK)) picked = bestD <= REACH ? best : -1;
    const hood = !ptr || bestD <= ON_BOX ? -1 : inside(ptr, hoods[1].outline) ? 1 : inside(ptr, hoods[0].outline) ? 0 : -1;
    if (hood >= 0) picked = -1;
    const bright = hood >= 0 ? -1 : picked >= 0 ? picked : lead;
    hoods.forEach((h, i) => h.sil.classList.toggle("hi", i === hood));
    // nearer boxes are further along, so they are painted later: the youngest first
    if (live.join() !== order) { order = live.join(); boxes.append(...live.slice().reverse().map((k) => pool[k % POOL].g)); }
    for (const k of live) pool[k % POOL].sil.classList.toggle("hi", k === bright);
    const say = hood >= 0 ? HOODS[hood] : picked < 0 ? "rest" : `box ${(picked % POOL) + 1}`;
    if (say !== said) read.textContent = said = say;
  }

  // Ambient: the belt runs whether or not anyone is there, and holds still only for a reader who asked for less motion.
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
  name: "belt",
  means: "A belt carries boxes from one hood into the next and never stops; the pointer lights the box nearest it, or the hood it is on.",
  rules: [1, 4, 5, 6, 7, 9],
  range: [0.6, 1, 1.6],
  tour: [[110, 121], [200, 150], [290, 219], null],
  mount,
};
