/**
 * Board: a slab with five bare sockets of different sizes, pinwheeled round a
 * 3 × 3 grid, and one loose tile hanging over them. The tile plays by itself:
 * it rises, glides over the next socket, takes its size and dips towards it,
 * never landing, holds a moment and moves on, round the pinwheel and into the
 * middle. Each socket has a peg: the one under the tile rises to meet it, its
 * neighbours' less and later, by distance. The pointer moves nothing: it only
 * takes the bright stroke from the tile to the socket under it. Under reduced
 * motion the tile stays high over the far socket. The slider is the pace.
 *
 * The pattern: an ambient loop on the kernel's clock. Tweens for each choice, a
 * hit test on the board's top (which never moves), and guides painted under the
 * plate they belong to.
 *
 * Home's empty-state figure, drawn with the hairline-create skill. To check it on the
 * skill's bench again, drop the import below (HL is a global there) and turn the
 * `export default { … }` at the end into `hairline({ … })`; see lib/hairline/README.md.
 */
import HL from "@/lib/hairline/kernel.js";

const {
  Cam, circ, clamp, extremes, facing, fit, open, poly, prism, proj, r2, rings, ringAt, run, seg, unproj,
  reducedMotion, tset, tval, tween, disposer, mk, pointer, put, register, solid,
} = HL;

const CELL = 40, EXT = 3 * CELL, M = 7, PB = 6, GAP = 3.5, PIT = 2.2, HOVER = 30, TT = 2.4, FITIN = 2.4;
/** The sockets as [i0, j0, i1, j1] in cells, far to near: no two alike in place, and none square but the middle one. */
const SOCKETS = [[0, 0, 1, 0], [2, 0, 2, 1], [0, 1, 0, 2], [1, 1, 1, 1], [1, 2, 2, 2]];
const HOME = 0, PEG = circ(2.3, 12), PEGIN = circ(1.3, 12), PMIN = 0.7, PMAX = 4.2, STEP = 55, DIP = 16, LIFT = 520;
/** The lap: round the pinwheel from the far socket, then into the middle. */
const ORDER = [0, 1, 4, 2, 3];
const rect = ([i0, j0, i1, j1], inset) => [i0 * CELL + inset, j0 * CELL + inset, (i1 + 1) * CELL - inset, (j1 + 1) * CELL - inset];

function mount({ stage, svg, read }, value) {
  const bag = disposer();
  let pace = value, k = -1, next = 0, dipAt = Infinity, hov = -1;

  // The camera is fitted to the board with the tile at its highest over the far socket.
  const C = Cam(45, 0.5, 1.6);
  fit(C, [[-M, -M, -PB], [EXT + M, EXT + M, -PB], [EXT + M, -M, -PB], [-M, EXT + M, -PB], [0, 0, HOVER + TT], [EXT, 0, HOVER + TT], [0, EXT, HOVER + TT]], 200, 166);
  const P = proj(C), front = facing(C);

  const g = mk("g", {}, svg);
  const [br, bi] = rings(-M, -M, EXT + M, EXT + M, 10, 2);
  put(solid(g), prism(P, front, br, bi, -PB, 0));

  // Each socket is a shallow pit: its rim on the board's top, the seam of its floor along the far walls,
  // and the peg a tile would sit on. Sockets go far to near, so appending is painting back to front.
  const cellOf = [], pegs = [], rims = [];
  SOCKETS.forEach((s, n) => {
    const [x0, y0, x1, y1] = rect(s, GAP), [ring] = rings(x0, y0, x1, y1, 6, 1);
    rims.push(mk("path", { d: poly(ringAt(P, ring, 0)) }, g));
    mk("path", { d: open(ringAt(P, run(ring, (q) => !front(q)).slice(1, -1), -PIT)), class: "nf lo" }, g);
    const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, shift = (ring) => ring.map((q) => ({ ...q, u: q.u + cx, v: q.v + cy }));
    pegs.push({ cx, cy, ring: shift(PEG), inner: shift(PEGIN), el: solid(g), h: tween(n === HOME ? 2.2 : PMIN), drawn: NaN });
    for (let i = s[0]; i <= s[2]; i++) for (let j = s[1]; j <= s[3]; j++) cellOf[i + 3 * j] = n;
  });

  // The drops are appended before the tile, so the tile covers where they start.
  const drops = mk("path", { class: "dash nf" }, g);
  const tile = solid(g);
  tile.sil.classList.add("hi");

  const home = rect(SOCKETS[HOME], GAP + FITIN);
  const box = home.map((v) => tween(v)), tz = tween(HOVER);
  let drawn = "";
  function draw(now) {
    const [x0, y0, x1, y1] = box.map((t) => tval(t, now)), z = tval(tz, now);
    const key = [x0, y0, x1, y1, z].map(r2).join();
    if (key === drawn) return;
    drawn = key;
    const [ring, inner] = rings(x0, y0, x1, y1, 4.5, 1.4);
    put(tile, prism(P, front, ring, inner, z, z + TT));
    drops.setAttribute("d", extremes(P, ring).map((q) => seg(P(q.u, q.v, z), P(q.u, q.v, 0))).join(""));
  }
  function drawPeg(peg, now) {
    const h = r2(tval(peg.h, now));
    if (h === peg.drawn) return;
    peg.drawn = h;
    put(peg.el, prism(P, front, peg.ring, peg.inner, -PIT, -PIT + h));
  }

  /** Sends the tile to the next socket of the lap: it rises as it glides, and the pegs answer by distance from where it is going. */
  function step(now) {
    k = (k + 1) % ORDER.length;
    const a = ORDER[k], to = rect(SOCKETS[a], GAP + FITIN), from = pegs[a];
    box.forEach((t, n) => tset(t, to[n], now, 0));
    tset(tz, HOVER, now, 0);
    pegs.forEach((peg) => {
      const d = Math.hypot(peg.cx - from.cx, peg.cy - from.cy) / CELL;
      tset(peg.h, clamp(PMAX - 1.9 * d, PMIN, PMAX), now, d * STEP);
    });
    dipAt = now + LIFT;
    next = now + 60000 / pace;
  }

  // Ambient: the loop runs with no input. Under reduced motion it never starts, and the rest pose stays.
  const B = register(stage, (_dt, now) => {
    if (!reducedMotion()) {
      if (now >= next) step(now);
      if (now >= dipAt) { tset(tz, HOVER - DIP, now, 0); dipAt = Infinity; }
    }
    draw(now);
    pegs.forEach((peg) => drawPeg(peg, now));
    return !reducedMotion();
  });
  bag.add(B.unregister);

  /** The socket whose cells hold the pointer, on the board's top, which never moves; -1 off the board. */
  function hit(p) {
    const [x, y] = unproj(C, p[0], p[1], 0);
    if (x < -M || y < -M || x > EXT + M || y > EXT + M) return -1;
    return cellOf[clamp(Math.floor(x / CELL), 0, 2) + 3 * clamp(Math.floor(y / CELL), 0, 2)];
  }

  /** The pointer moves nothing: the socket under it takes the bright stroke, and the tile gives it up. */
  function light(a) {
    if (a === hov) return;
    hov = a;
    rims.forEach((rim, n) => rim.classList.toggle("hi", n === a));
    tile.sil.classList.toggle("hi", a < 0);
    read.textContent = a < 0 ? "rest" : `slot ${a + 1}`;
  }

  bag.add(pointer(stage, { move: (p) => light(hit(p)), leave: () => light(-1) }));
  bag.add(() => svg.replaceChildren());

  return {
    set: (v) => { pace = v; },
    destroy: bag.dispose,
  };
}

export default {
  name: "board",
  means: "A bare board of five sockets: a loose tile tours them by itself, taking each one's size and dipping, never landing.",
  rules: [2, 4, 5, 7, 8],
  range: [18, 27, 40],
  tour: [[178, 214], [133, 169], [268, 191], null],
  mount,
};
