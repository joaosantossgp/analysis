/**
 * Mould: four round blocks standing in a loose group beside a tray of four
 * square sockets. It plays by itself: one block at a time lifts from the group,
 * takes its socket's square footprint (its height gives way, so it holds as
 * much), hangs over its socket without landing, then goes back and turns round
 * again; then the next takes its turn. The travelling block is the bright one.
 * The pointer moves nothing: it only takes the bright stroke to the block or
 * socket under it. The slider is the pace, in turns a minute.
 *
 * The pattern: an ambient loop on the kernel's clock. One eased turn per block,
 * a hit test on the rest poses (block tops and the tray's top), and the block
 * in the air painted last only while it is above everything else. Under
 * reduced motion it holds one pose: a block square over its socket.
 *
 * Home's upgrade-notice figure, drawn with the hairline-create skill. To check it on the
 * skill's bench again, drop the import below (HL is a global there) and turn the
 * `export default { … }` at the end into `hairline({ … })`; see lib/hairline/README.md.
 */
import HL from "@/lib/hairline/kernel.js";

const {
  Cam, bezier, clamp, extremes, facing, fit, lerp, open, poly, prism, proj, r2, rings, ringAt, rrect, run, seg, unproj,
  reducedMotion, disposer, mk, pointer, put, register, solid,
} = HL;

const N = 4, CELL = 36, EXT = N * CELL, M = 7, PB = 6, GAP = 4, PIT = 2.2, FITIN = 2.2, HOVER = 14;
const R = 11, HALF = CELL / 2 - GAP - FITIN, SQ = 3.5, KEEP = (Math.PI * R * R) / (4 * HALF * HALF);
/** The blocks as [x, y, height], far to near: one shape, no two alike in place or height. Block k belongs to socket k. */
const BLOCKS = [[13, 84, 11], [53, 96, 8], [89, 80, 13], [129, 92, 10]];
/** A turn, as shares of it: out, hold, back, and a breath on the ground. CLEAR is the height above which a block is over every other. */
const OUT = 0.36, HOLD = 0.26, BACK = 0.36, STILL = 1, CLEAR = 13.5, EASE = bezier(0.45, 0, 0.2, 1);

function mount({ stage, svg, read }, value) {
  const bag = disposer();
  let pace = value, t = 0, turn = 0, hot = null, lit = null;

  // The camera is fitted to the tray and the group, with a block hanging over each end of the tray.
  const C = Cam(45, 0.5, 1.8);
  const top = PB + HOVER + 13;
  fit(C, [[-M, -M, 0], [EXT + M, -M, 0], [EXT + M, 108, 0], [-M, 108, 0], [0, 0, top], [EXT, 0, top], [0, CELL, top]], 200, 166);
  const P = proj(C), front = facing(C);

  const g = mk("g", {}, svg);
  const [tr, ti] = rings(-M, -M, EXT + M, CELL + M, 10, 2);
  put(solid(g), prism(P, front, tr, ti, 0, PB));

  // Each socket is a shallow square pit: its rim on the tray's top and the seam of its floor along the far walls.
  const rims = [];
  for (let k = 0; k < N; k++) {
    const [ring] = rings(k * CELL + GAP, GAP, (k + 1) * CELL - GAP, CELL - GAP, 4, 1);
    rims.push(mk("path", { d: poly(ringAt(P, ring, PB)) }, g));
    mk("path", { d: open(ringAt(P, run(ring, (q) => !front(q)).slice(1, -1), PB - PIT)), class: "nf lo" }, g);
  }

  // The drops fall on the tray, which every standing block is in front of; the block in the air is painted last, in `air`.
  const drops = mk("path", { class: "dash nf" }, g), ground = mk("g", {}, g), air = mk("g", {}, g);
  const blocks = BLOCKS.map(([bx, by, h], k) => ({ k, bx, by, h, sx: k * CELL + CELL / 2, sy: CELL / 2, el: solid(ground), up: false, drawn: "" }));

  /** Puts a block's group in the air, or back in its place among the standing ones (far to near). */
  function layer(b, up) {
    b.up = up;
    if (up) return air.append(b.el.g);
    const next = blocks.slice(b.k + 1).find((o) => !o.up);
    ground.insertBefore(b.el.g, next ? next.el.g : null);
  }

  /** Block b at q of its way out, 0 standing to 1 hanging: it rises first, and glides and reshapes once it is clear. */
  function draw(b, q) {
    const z = (PB + HOVER) * EASE(clamp(q / 0.4, 0, 1)), m = EASE(clamp((q - 0.3) / 0.7, 0, 1));
    const key = r2(z) + "," + r2(m);
    if (key === b.drawn) return;
    b.drawn = key;
    if (z >= CLEAR !== b.up) layer(b, z >= CLEAR);
    const x = lerp(b.bx, b.sx, m), y = lerp(b.by, b.sy, m), half = lerp(R, HALF, m), r = lerp(R, SQ, m), b1 = 1.4;
    const ring = rrect(x - half, y - half, x + half, y + half, r, 8);
    const inner = rrect(x - half + b1, y - half + b1, x + half - b1, y + half - b1, r - b1, 8);
    put(b.el, prism(P, front, ring, inner, z, z + lerp(b.h, b.h * KEEP, m)));
    // Dashed drops only while the block hangs over the tray: nothing nearer than the tray can be crossed there.
    drops.setAttribute("d", z > PB && y + half < CELL + M ? extremes(P, ring).map((s) => seg(P(s.u, s.v, z), P(s.u, s.v, PB))).join("") : "");
  }

  /** The bright stroke: the part under the pointer, else the block whose turn it is. One place at a time. */
  function light() {
    const el = hot ? (hot.socket ? rims[hot.k] : blocks[hot.k].el.sil) : blocks[turn].el.sil;
    if (el === lit) return;
    if (lit) lit.classList.remove("hi");
    (lit = el).classList.add("hi");
  }

  blocks.forEach((b) => draw(b, 0));
  const B = register(stage, (dt) => {
    const still = reducedMotion();
    if (!still) t += (dt * pace) / 60;
    const u = t - Math.floor(t), now = still ? STILL : Math.floor(t) % N;
    const q = still || (u >= OUT && u < OUT + HOLD) ? 1 : u < OUT ? u / OUT : clamp(1 - (u - OUT - HOLD) / BACK, 0, 1);
    if (now !== turn) { draw(blocks[turn], 0); turn = now; }
    draw(blocks[turn], q);
    light();
    return !still;
  });
  bag.add(B.unregister);

  /** The part whose rest pose holds the pointer: a block (its top, waist or foot), else the socket under it; null elsewhere. */
  function hit(p) {
    for (let k = N - 1; k >= 0; k--) {
      const b = blocks[k];
      for (const z of [b.h, b.h / 2, 0]) {
        const [x, y] = unproj(C, p[0], p[1], z);
        if (Math.hypot(x - b.bx, y - b.by) < R + 2) return { k, socket: false };
      }
    }
    const [x, y] = unproj(C, p[0], p[1], PB);
    if (x < -M || y < -M || x > EXT + M || y > CELL + M) return null;
    return { k: clamp(Math.floor(x / CELL), 0, N - 1), socket: true };
  }

  function point(part) {
    hot = part;
    read.textContent = part ? `${part.socket ? "socket" : "block"} ${part.k + 1}` : "rest";
    light();
  }

  bag.add(pointer(stage, { move: (p) => point(hit(p)), leave: () => point(null) }));
  bag.add(() => svg.replaceChildren());

  return { set: (v) => { pace = v; }, destroy: bag.dispose };
}

export default {
  name: "mould",
  means: "Round blocks take turns leaving the group, turning square and hanging over their socket in the tray; the pointer only lights a part.",
  rules: [1, 4, 5, 6, 7, 9],
  range: [6, 10, 16],
  tour: [[118, 192], [310, 192], [82, 154], null],
  mount,
};
