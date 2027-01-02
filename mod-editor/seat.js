// SPDX-License-Identifier: AGPL-3.0-or-later
// Ornaments stay on the cloth, or on the skin, when the body under them changes its size.
//
// A bow, a button or a bracelet is a piece of its own, held by a bone that knows nothing of the new girth, so a thicker body can swallow it. Here
// every such piece remembers what it lies on, how far over it, and how much of it can be seen. One that is hidden afterwards is brought out again in two
// ways, and the better one stays; if neither shows more of it, it stays where it is.
import {standing} from "./body.js";
import {swingKind} from "./model.js";
import {piecesOf} from "./pieces.js";

const SMALL = .03, BASE = .004; // Square metres: an ornament is no larger; what it can lie on is no smaller.
const REACH = .025, TOUCH = .006, CELL = .02; // Metres: how far off it may hang, how much farther than its nearest point still counts as its foot, the grid of the search.
const CLOSE = .004, DEEP = .16, SAME = 3e-4, ROUND = .03, TURNS = 5, FEET = 80; // Metres: what touches another ornament, how deep it is looked for, what counts as the same surface, and how far the move of one foot reaches.
const FAR = .25, LOOKS = 120, SIDES = Array.from({length: 8}, (_, i) => [Math.sin(i * Math.PI / 4), 0, Math.cos(i * Math.PI / 4)]), HIDDEN = .97, BETTER = 1.03; // Metres: how far off something still hides it; from how many of its triangles and from where it is looked at.
const HANGING = new Set(["ribbon", "charm", "necklace", "strap", "tie", "wing"]);

const minus = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const at = (points, i) => [points[i * 3], points[i * 3 + 1], points[i * 3 + 2]], key = (x, y, z) => ((x + 512) * 1024 + y + 512) * 1024 + z + 512, cellOf = p => key(Math.floor(p[0] / CELL), Math.floor(p[1] / CELL), Math.floor(p[2] / CELL));
/** The nearest place of a triangle: [distance, share of the second corner, share of the third]. */
function nearest(p, a, b, c) {
  const ab = minus(b, a), ac = minus(c, a), ap = minus(p, a), d1 = dot(ab, ap), d2 = dot(ac, ap), to = (u, v) => [Math.hypot(ap[0] - ab[0] * u - ac[0] * v, ap[1] - ab[1] * u - ac[1] * v, ap[2] - ab[2] * u - ac[2] * v), u, v]; if (d1 <= 0 && d2 <= 0) return to(0, 0);
  const bp = minus(p, b), d3 = dot(ab, bp), d4 = dot(ac, bp); if (d3 >= 0 && d4 <= d3) return to(1, 0); const vc = d1 * d4 - d3 * d2; if (vc <= 0 && d1 >= 0 && d3 <= 0) return to(d1 / (d1 - d3 || 1), 0);
  const cp = minus(p, c), d5 = dot(ab, cp), d6 = dot(ac, cp); if (d6 >= 0 && d5 <= d6) return to(0, 1); const vb = d5 * d2 - d1 * d6; if (vb <= 0 && d2 >= 0 && d6 <= 0) return to(0, d2 / (d2 - d6 || 1));
  const va = d3 * d6 - d5 * d4; if (va <= 0 && d4 - d3 >= 0 && d5 - d6 >= 0) { const w = (d4 - d3) / (d4 - d3 + d5 - d6 || 1); return to(1 - w, w); } const all = va + vb + vc; return all ? to(vb / all, vc / all) : to(0, 0);
}
/** The triangles that an ornament can lie on, by where they are now. */
function ground(points, triangles, of, base) {
  const cells = new Map(); triangles.forEach(({corners}, t) => { if (of[t] < 0 || !base[of[t]]) return; const [a, b, c] = corners, low = [0, 0, 0], high = [0, 0, 0]; for (let k = 0; k < 3; k++) { const x = points[a * 3 + k], y = points[b * 3 + k], z = points[c * 3 + k]; low[k] = Math.floor((Math.min(x, y, z) - REACH / 2) / CELL); high[k] = Math.floor((Math.max(x, y, z) + REACH / 2) / CELL); }
    for (let x = low[0]; x <= high[0]; x++) for (let y = low[1]; y <= high[1]; y++) for (let z = low[2]; z <= high[2]; z++) { const name = key(x, y, z), row = cells.get(name); if (row) row.push(t); else cells.set(name, [t]); } }); return cells;
}
/** What lies over a place in one direction: the distance of the farthest outside of a cloth for each piece. */
function over(points, triangles, of, cells, from, way) {
  const found = new Map(), seen = new Set(); let last; for (let far = 0; far <= DEEP; far += CELL / 2) { const name = cellOf([0, 1, 2].map(k => from[k] + way[k] * far)); if (name === last) continue; last = name;
    for (const t of cells.get(name) ?? []) { if (seen.has(t)) continue; seen.add(t); const [a, b, c] = triangles[t].corners.map(i => at(points, i)), e = minus(b, a), f = minus(c, a), q = cross(way, f), d = dot(e, q); if (d < 1e-14) continue; // Only what shows its outside to where the ornament looks; the other side is a lining.
      const s = minus(from, a), u = dot(s, q) / d; if (u < 0 || u > 1) continue; const r = cross(s, e), v = dot(way, r) / d; if (v < 0 || u + v > 1) continue; const hit = dot(f, r) / d; if (hit > SAME && hit < DEEP && !(found.get(of[t]) >= hit)) found.set(of[t], hit); } }
  return found;
}
const wayOf = (points, {corners}) => { const [a, b, c] = corners.map(i => at(points, i)), n = cross(minus(b, a), minus(c, a)), long = Math.hypot(...n); return long > 1e-14 ? n.map(v => v / long) : null; };

/** The ornaments of a mesh: sets of pieces that hang together, without those that are sewn to the cloth. */
function ornaments(model, mesh) {
  const {list, of, triangles} = piecesOf(model, mesh), kinds = mesh.bones.map(id => { const name = model.bones.get(id)?.name ?? ""; return /_S(_|$|\d)/.test(name) ? swingKind(name) : null; }), held = list.map(() => ({all: 0, free: 0, hanging: 0}));
  triangles.forEach(({corners}, t) => { if (of[t] < 0) return; const row = held[of[t]]; for (const point of corners) for (let k = point * 4; k < point * 4 + 4; k++) { const part = mesh.weights[k], kind = kinds[mesh.joints[k]]; row.all += part; if (kind) row.free += part; if (HANGING.has(kind)) row.hanging += part; } });
  const small = list.map((piece, i) => !piece.skin && (piece.area < SMALL || held[i].hanging > held[i].all / 2)), up = list.map((_, i) => i), root = i => { while (up[i] !== i) i = up[i] = up[up[i]]; return i; }, join = (a, b) => { up[root(a)] = root(b); };
  const places = new Map(), sewn = [], points = mesh.original ?? mesh.positions; triangles.forEach(({corners}, t) => { if (of[t] >= 0) for (const point of corners) { const name = at(points, point).map(v => Math.round(v / 1e-5)).join(), row = places.get(name); if (row) row.add(of[t]); else places.set(name, new Set([of[t]])); } });
  for (const row of places.values()) { const own = [...row].filter(i => small[i]); own.forEach(i => join(i, own[0])); if (own.length && own.length < row.size) sewn.push(own[0]); }
  const strand = new Map(); list.forEach((piece, i) => { if (!small[i]) return; if (piece.on !== null && small[piece.on]) join(i, piece.on); const name = /_S(_|$|\d)/.test(piece.bone) && HANGING.has(swingKind(piece.bone)) && piece.bone.replace(/\d*_S.*$/, ""); if (name) { if (strand.has(name)) join(i, strand.get(name)); else strand.set(name, i); } }); // The loops and the ends of one bow.
  const torn = new Set(sewn.map(root)), cells = new Map(); triangles.forEach(({corners}, t) => { if (of[t] < 0 || !small[of[t]] || torn.has(root(of[t]))) return; for (const point of corners) { const name = at(points, point).map(v => Math.round(v / CLOSE)).join(), other = cells.get(name); if (other === undefined) cells.set(name, of[t]); else join(of[t], other); } }); // What touches stays one over the other.
  const sets = new Map(); list.forEach((_, i) => { if (!small[i] || torn.has(root(i))) return; const own = root(i), set = sets.get(own) ?? sets.set(own, {pieces: [], points: new Set(), all: 0, free: 0}).get(own); set.pieces.push(i); set.all += held[i].all; set.free += held[i].free; });
  const home = new Map(); for (const set of sets.values()) for (const i of set.pieces) home.set(i, set); triangles.forEach(({corners}, t) => { const set = home.get(of[t]); if (set) for (const point of corners) set.points.add(point); });
  const free = point => { let sum = 0; for (let k = point * 4; k < point * 4 + 4; k++) if (kinds[mesh.joints[k]]) sum += mesh.weights[k]; return sum > .5; }; return {free, sets: [...sets.values()].filter(set => set.points.size > 2), base: list.map((piece, i) => !small[i] && piece.area >= BASE)};
}
/** What every ornament lies on, in the model as it stands now: for some of its points the triangle under them, and the cloths over them. */
export function seats(model) {
  return model.meshes.map(mesh => { if (!mesh.colors || !mesh.uv || !mesh.weights) return null; const {sets, base, free} = ornaments(model, mesh); if (!sets.length) return null; const {of, triangles} = piecesOf(model, mesh), {points} = standing(model, mesh), cells = ground(points, triangles, of, base), rows = [];
    for (const {points: own, pieces, free: loose, all} of sets) { const list = [...own], step = Math.max(1, Math.floor(list.length / FEET / 2)), feet = [], swings = loose > all / 2; let least = Infinity;
      for (let i = 0; i < list.length; i += step) { const p = at(points, list[i]); let far = REACH, t = -1, u = 0, v = 0; for (const own of cells.get(cellOf(p)) ?? []) { const {corners} = triangles[own]; if (!swings && corners.every(free)) continue; const [a, b, c] = corners.map(i => at(points, i)), [d, x, y] = nearest(p, a, b, c); if (d >= far) continue; const way = wayOf(points, triangles[own]); if (way && dot(minus(p, a), way) > -TOUCH / 4) { far = d; t = own; u = x; v = y; } } // It lies on the outside.
        if (t >= 0) { least = Math.min(least, far); feet.push({point: list[i], t, far, u, v}); } }
      const near = feet.filter(foot => foot.far < least + TOUCH), some = near.length > FEET ? Array.from({length: FEET}, (_, i) => near[Math.floor(i * near.length / FEET)]) : near; if (!some.length) continue;
      for (const foot of some) { const way = wayOf(points, triangles[foot.t]); foot.over = new Set(over(points, triangles, of, cells, at(points, foot.point), way).keys()); foot.height = dot(minus(at(points, foot.point), placeOf(points, triangles[foot.t], foot)), way); }
      const row = {points: list, feet: some, near: shares(points, list, some), pieces, looks: looksOf(points, triangles, of, pieces)}; row.seen = seen(points, triangles, cells, row); rows.push(row); }
    return rows.length ? {rows, base} : null; });
}
/** How much each foot counts for each point of its ornament. */
function shares(points, all, feet) {
  const out = new Float32Array(all.length * feet.length); all.forEach((point, n) => feet.forEach((foot, f) => { const d = (points[point * 3] - points[foot.point * 3]) ** 2 + (points[point * 3 + 1] - points[foot.point * 3 + 1]) ** 2 + (points[point * 3 + 2] - points[foot.point * 3 + 2]) ** 2; out[n * feet.length + f] = Math.exp(-d / (2 * ROUND * ROUND)) + 1e-9 / (1e-4 + d); })); return out;
}
const placeOf = (points, {corners}, {u, v}) => { const [a, b, c] = corners.map(i => at(points, i)); return [0, 1, 2].map(k => a[k] + (b[k] - a[k]) * u + (c[k] - a[k]) * v); };
/** Some triangles of an ornament, for a look at it. */
function looksOf(points, triangles, of, pieces) { const own = new Set(pieces), list = []; of.forEach((piece, t) => { if (own.has(piece)) list.push(t); }); return list.length <= LOOKS ? list : Array.from({length: LOOKS}, (_, i) => list[Math.floor(i * list.length / LOOKS)]); }
/** Whether a cloth or the skin is in the way from a place in one direction. */
function hidden(points, triangles, cells, from, way) {
  const known = new Set(); let last; for (let far = 0; far <= FAR; far += CELL / 2) { const name = cellOf([from[0] + way[0] * far, from[1] + way[1] * far, from[2] + way[2] * far]); if (name === last) continue; last = name;
    for (const t of cells.get(name) ?? []) { if (known.has(t)) continue; known.add(t); const [i, j, k] = triangles[t].corners, ax = points[i * 3], ay = points[i * 3 + 1], az = points[i * 3 + 2], ex = points[j * 3] - ax, ey = points[j * 3 + 1] - ay, ez = points[j * 3 + 2] - az, fx = points[k * 3] - ax, fy = points[k * 3 + 1] - ay, fz = points[k * 3 + 2] - az;
      const qx = way[1] * fz - way[2] * fy, qy = way[2] * fx - way[0] * fz, qz = way[0] * fy - way[1] * fx, d = ex * qx + ey * qy + ez * qz; if (Math.abs(d) < 1e-14) continue; const sx = from[0] - ax, sy = from[1] - ay, sz = from[2] - az, u = (sx * qx + sy * qy + sz * qz) / d; if (u < 0 || u > 1) continue;
      const rx = sy * ez - sz * ey, ry = sz * ex - sx * ez, rz = sx * ey - sy * ex, v = (way[0] * rx + way[1] * ry + way[2] * rz) / d; if (v < 0 || u + v > 1) continue; if ((fx * rx + fy * ry + fz * rz) / d > SAME) return true; } }
  return false;
}
/** How much of an ornament can be seen from around the character. */
function seen(points, triangles, cells, {looks}) {
  let sum = 0; for (const t of looks) { const [a, b, c] = triangles[t].corners.map(i => at(points, i)), n = cross(minus(b, a), minus(c, a)), long = Math.hypot(...n); if (!(long > 1e-14)) continue; const middle = [0, 1, 2].map(k => (a[k] + b[k] + c[k]) / 3); for (const way of SIDES) { const share = dot(n, way); if (share > .2 * long && !hidden(points, triangles, cells, middle, way)) sum += share; } } return sum;
}
/** Two ways out for a foot: back to its distance over what it lay on, or out of everything that is over it now and was not before. */
const WAYS = [
  (points, triangles, of, cells, foot, way) => foot.height - dot(minus(at(points, foot.point), placeOf(points, triangles[foot.t], foot)), way),
  (points, triangles, of, cells, foot, way) => { let most = 0; for (const [piece, far] of over(points, triangles, of, cells, at(points, foot.point), way)) if (!foot.over.has(piece)) most = Math.max(most, far); return most && most + Math.min(foot.far, .002) + SAME; },
];
/** Brings the ornaments out of the cloth; ``found`` is what ``seats`` gave before the size changed. The cloth stays. */
export function reseat(model, found) {
  model.meshes.forEach((mesh, i) => { if (!found[i]) return; const {of, triangles} = piecesOf(model, mesh), {points, turns} = standing(model, mesh), cells = ground(points, triangles, of, found[i].base);
    for (const row of found[i].rows) { const {points: own, feet, near} = row; if (!(row.seen > 0)) continue; const now = seen(points, triangles, cells, row); if (now >= row.seen * HIDDEN) continue;
      const before = own.map(point => at(points, point)), back = () => own.forEach((point, n) => points.set(before[n], point * 3)); let best = null, most = now * BETTER + row.seen * .01;
      for (const out of WAYS) { for (let turn = 1; turn <= TURNS; turn++) { const by = feet.map(foot => { const way = wayOf(points, triangles[foot.t]); if (!way) return null; const far = out(points, triangles, of, cells, foot, way); return way.map(v => v * (far > 0 ? far : 0)); }); if (!by.some(move => move && Math.hypot(...move) > SAME)) break;
          own.forEach((point, n) => { const sum = [0, 0, 0]; let all = 0; for (let f = 0; f < by.length; f++) { const w = by[f] && near[n * by.length + f]; if (!w) continue; all += w; for (let k = 0; k < 3; k++) sum[k] += by[f][k] * w; } if (all) for (let k = 0; k < 3; k++) points[point * 3 + k] += sum[k] / all; }); }
        const shown = seen(points, triangles, cells, row); if (shown > most) { most = shown; best = own.map(point => at(points, point)); } back(); }
      best?.forEach((place, n) => { points.set(place, own[n] * 3); put(mesh, turns, own[n], minus(place, before[n])); }); } });
}
/** Moves a point of the file so that it stands ``by`` further in the world. */
function put(mesh, turns, point, [u, v, w]) {
  const [a, b, c, d, e, f, g, h, k] = turns.subarray(point * 9, point * 9 + 9), size = a * (e * k - f * h) - d * (b * k - c * h) + g * (b * f - c * e); if (!u && !v && !w || Math.abs(size) < 1e-6) return;
  mesh.positions[point * 3] += (u * (e * k - f * h) + v * (g * f - d * k) + w * (d * h - g * e)) / size; mesh.positions[point * 3 + 1] += (u * (h * c - b * k) + v * (a * k - g * c) + w * (g * b - a * h)) / size; mesh.positions[point * 3 + 2] += (u * (b * f - e * c) + v * (d * c - a * f) + w * (a * e - d * b)) / size;
}
