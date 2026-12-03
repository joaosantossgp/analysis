/**
 * Shelf: a shelving unit of three bare shelves under a cap, with dividers that
 * have nothing between them and a cobweb across the upper corner. Nothing on
 * the unit moves. A fly has the place to itself: it wanders in front of the
 * open bays all the time, also at rest. The pointer picks a shelf, and its
 * board takes the bright stroke; at rest the top shelf is bright, under the
 * web. The slider is the fly's pace.
 *
 * The pattern: one of many, with an ambient part. The choice is a stroke and
 * nothing else, read on the unit's front plane, which never moves; the fly is
 * the only loop, and it stands still under reduced motion.
 *
 * Home's empty-state figure, drawn with the hairline-create skill. To check it on the
 * skill's bench again, drop the import below (HL is a global there) and turn the
 * `export default { … }` at the end into `hairline({ … })`; see lib/hairline/README.md.
 */
import HL from "@/lib/hairline/kernel.js";

const {
  Cam, facing, fit, lerp, open, prism, proj, r2, rad, reducedMotion, rings, seg,
  disposer, mk, place, pointer, put, register, solid,
} = HL;

const W = 160, D = 20, H = 104, T = 4, TS = 3.5, TC = 3.5, OV = 2, TB = 3;
/** The boards' undersides, bottom to top, and each shelf's pair of dividers: no two shelves alike. */
const Z = [5, 35, 65], ENDS = [[84, 120], [38, 70], [80, 112]];
const HOME = Z.length - 1;
/** The web's spokes, as [degrees below the cap, length], fanned from the corner where the cap meets the far upright. */
const SPOKES = [[0, 46], [21, 38], [45, 33], [69, 29], [90, 31]], RUNGS = [0.4, 0.7, 1], SAG = 0.2;
/** The fly: how far in front of the unit it keeps, its lap in radians a second at pace 1, and its wings' reach and beat. */
const OUT = 9, LAP = 0.42, WING = 4.2, BEAT = 38;

function mount({ stage, svg, read }, value) {
  const bag = disposer();
  let pace = value, act = -1, lap = 0.9;

  // Nothing leaves the unit's own box, so the camera is fitted to it.
  const C = Cam(45, 0.5, 1.45), box = [];
  for (const x of [-OV, W + OV]) for (const y of [-OV, D + OV]) for (const z of [0, H + TC]) box.push([x, y, z]);
  fit(C, box, 200, 166);
  const P = proj(C), front = facing(C);

  // Back to front: the far upright, each shelf with its dividers from the floor up, the web, the near upright, the cap, the fly.
  const g = mk("g", {}, svg);
  put(solid(g), prism(P, front, ...rings(0, 0, T, D, 1.5, 1), 0, H));
  const boards = Z.map((z, i) => {
    const board = solid(g);
    put(board, prism(P, front, ...rings(T, 0, W - T, D, 1.5, 1.2), z, z + TS));
    board.sil.classList.toggle("hi", i === HOME);
    for (const x of ENDS[i]) put(solid(g), prism(P, front, ...rings(x, 1, x + TB, D - 1, 1.2, 0.9), z + TS, Z[i + 1] ?? H));
    return board;
  });

  // The cobweb, on the front plane: spokes out of the corner, and rungs that sag towards it.
  const at = (k, f) => [T + Math.cos(rad(SPOKES[k][0])) * SPOKES[k][1] * f, H - Math.sin(rad(SPOKES[k][0])) * SPOKES[k][1] * f];
  const onFront = ([x, z]) => P(x, D - 1, z);
  mk("path", { d: SPOKES.slice(1, -1).map((_, k) => seg(onFront([T, H]), onFront(at(k + 1, 1)))).join(""), class: "nf" }, g);
  mk("path", {
    d: RUNGS.map((f) => {
      const pts = [];
      for (let k = 0; k < SPOKES.length - 1; k++) {
        const a = at(k, f), b = at(k + 1, f), m = [lerp((a[0] + b[0]) / 2, T, SAG), lerp((a[1] + b[1]) / 2, H, SAG)];
        for (let s = k ? 1 : 0; s <= 4; s++) {
          const u = s / 4, q = (j) => (1 - u) * (1 - u) * a[j] + 2 * u * (1 - u) * (2 * m[j] - (a[j] + b[j]) / 2) + u * u * b[j];
          pts.push(onFront([q(0), q(1)]));
        }
      }
      return open(pts);
    }).join(""),
    class: "nf lo",
  }, g);

  put(solid(g), prism(P, front, ...rings(W - T, 0, W, D, 1.5, 1), 0, H));
  put(solid(g), prism(P, front, ...rings(-OV, -OV, W + OV, D + OV, 3, 1.4), H, H + TC));

  // The fly: a body and two wing strokes, on a plane in front of the unit, so it is always painted last.
  const wings = mk("path", { class: "nf" }, g), body = mk("circle", { r: 1.9, class: "dot m" }, g);
  /** Where the fly is at lap angle a: a wandering figure over the open bays, which never leaves the unit's front. */
  const where = (a) => P(W / 2 - 6 + 56 * Math.sin(a) + 7 * Math.sin(3.7 * a), D + OUT, H / 2 + 4 + 34 * Math.sin(1.7 * a + 0.6) + 5 * Math.sin(5.3 * a));
  function fly(now) {
    const [x, y] = where(lap), up = WING * (0.45 + 0.4 * Math.sin(now / BEAT));
    place(body, [r2(x), r2(y)]);
    wings.setAttribute("d", seg([x, y], [r2(x - WING), r2(y - up)]) + seg([x, y], [r2(x + WING), r2(y - up)]));
  }
  // The one ambient loop: it asks for the next frame unless the reader asked for less motion, and then the fly stands still.
  const B = register(stage, (dt, now) => {
    const still = reducedMotion();
    if (!still) lap += Math.min(dt, 0.05) * LAP * pace;
    fly(still ? 0 : now);
    return !still;
  });
  bag.add(B.unregister);

  /** The shelf whose bay holds the pointer, read on the unit's front plane, which never moves; -1 off the unit. */
  const o = P(0, D, 0), px = P(1, D, 0), pz = P(0, D, 1);
  const ex = [px[0] - o[0], px[1] - o[1]], ez = [pz[0] - o[0], pz[1] - o[1]], det = ex[0] * ez[1] - ex[1] * ez[0];
  function hit(p) {
    const qx = p[0] - o[0], qy = p[1] - o[1];
    const x = (qx * ez[1] - qy * ez[0]) / det, z = (ex[0] * qy - ex[1] * qx) / det;
    if (x < -OV || x > W + D || z < 0 || z > H + TC) return -1;
    let i = 0;
    while (i < HOME && z >= Z[i + 1]) i++;
    return i;
  }

  /** Lights shelf a; -1 gives the bright back to the top shelf. Nothing moves. */
  function setActive(a) {
    if (a === act) return;
    act = a;
    boards.forEach((b, i) => b.sil.classList.toggle("hi", i === (a < 0 ? HOME : a)));
    read.textContent = a < 0 ? "rest" : `shelf ${Z.length - a} · 0`;
  }

  bag.add(pointer(stage, { move: (p) => setActive(hit(p)), leave: () => setActive(-1) }));
  bag.add(() => svg.replaceChildren());

  return {
    set: (v) => { pace = v; },
    destroy: bag.dispose,
  };
}

export default {
  name: "shelf",
  means: "Three bare shelves under a cobweb, with a fly that has the place to itself: the pointer lights the shelf under it, which holds none.",
  rules: [1, 4, 5, 7, 9],
  range: [0.5, 1, 1.8],
  tour: [[163, 119], [163, 163], [210, 224], null],
  mount,
};
