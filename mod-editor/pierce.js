// SPDX-License-Identifier: AGPL-3.0-or-later
// Finds where the body, or a cloth under another one, comes out through what covers it while the character dances.
//
// Every place of the outfit that lies under cloth in the pose of the file is remembered with the cloth over it. In each moment of a dance the
// nearest place of that cloth is followed along its net; a place that is then outside of everything that covered it can be seen.
import {swingKind} from "./model.js";
import {Actor} from "./motion.js";
import {piecesOf} from "./pieces.js";
import {widen} from "./room.js";

const REACH = .04, CELL = .02, LEAST = .0002; // Metres: how far off a cloth still covers a place, the grid of the search, and what counts as the same surface.
export const OUT = .0015; // What comes out less than this is not seen on a screen.
const EVERY = 4, WAIT = 5; // Looks until a place that did not show is tested again.
const FAR = .03; // Farther out than this the cloth has gone elsewhere, such as a lifted skirt.
const LAYERS = 3; // Cloths over one place that are followed.
const LOOSE = new Set(["ribbon", "charm", "necklace", "strap", "tie", "tail", "wing"]), COVER = .005, INNER = .002; // What hangs about covers nothing and may be anywhere; square metres of a cloth that covers and of one that is covered.

/** What covers what in an outfit as it is now. */
export class Covers {
  constructor(model) { this.model = model; this.meshes = model.meshes.map(mesh => mesh.weights && mesh.colors && mesh.uv ? new Net(model, mesh) : null).filter(Boolean); }
  get size() { return this.meshes.reduce((sum, net) => sum + net.count, 0); }
  /** Looks at the present pose of ``actor``: calls ``found(net, sample, depth)`` for every place that is out. */
  look(actor, part, found) { for (const net of this.meshes) net.look(actor.matrices(part, net.mesh), found); }
  /** Forgets where the cloths were and what came out: for the beginning of a dance. */
  anew() { for (const net of this.meshes) { net.now.set(net.over); net.most.fill(0); net.wait.fill(0); } }
}

/** Where on the character a bone is: {kind: "skirt", "coat"… or null for the body, bone: one name for each limb}. */
function spotOf(name) { const kind = /_S(_|$|\d)/.test(name) ? swingKind(name) : null; return kind && kind !== "other" ? {kind, bone: name.match(/^Left|^Right/)?.[0] ?? ""} : {kind: null, bone: name.replace(/^Spine\d?$/, "Spine").replace(/^(Left|Right)(Hand|Foot|Toe).*/, (all, side, limb) => side + (limb === "Toe" ? "Foot" : limb)).replace(/^(Left|Right)(UpLeg|Leg|Shoulder|ForeArm|Arm|Bust|Breast)[^a-z].*/, "$1$2")}; }

/** Dances with the outfit: ``dances`` are rows of {id, load} and ``load`` gives the motion. ``pause`` is waited for again and again so that the page
 *  stays alive, and ends the search by throwing. Gives the places that came out, the deepest first. */
export async function search(model, dances, {pause = async () => {}, every = EVERY} = {}) {
  const covers = new Covers(model), actor = new Actor([["body", model]]), found = new Map(), frames = new Map(); let last = performance.now(), number = 0;
  const keep = (name, by) => { const row = frames.get(name); if (row && !(row.used += by)) frames.delete(name); };
  for (const {id, load} of dances) { const motion = await load(), end = Math.floor(motion.length * 60); covers.anew(); actor.jump();
    for (let frame = 0; frame <= end; frame++) { actor.pose(motion.muscles(frame / 60)); actor.finish(1);
      if (frame % every === 0) covers.look(actor, "body", (net, i, depth, over, way) => { const name = net.number0 + i, old = found.get(name), at = id + "@" + frame; old?.dances.add(id); if (old && depth <= old.depth) return;
        if (!frames.has(at)) frames.set(at, {used: 0, held: covers.meshes.map(row => ({matrices: actor.matrices("body", row.mesh).slice(), now: row.now.slice()}))}); keep(at, 1); if (old) keep(old.frame, -1); found.set(name, {net, i, depth, over, way, dance: id, time: frame / 60, frame: at, dances: old?.dances ?? new Set([id])}); });
      if (performance.now() - last > 30) { await pause((number + frame / end) / dances.length); last = performance.now(); } } number++; }
  return {rows: [...found.values()], covers, frames};
}

/** The rows of a search by where they are on the character, the skin first and then the deepest. */
export function gather(rows) {
  const places = new Map(); for (const row of rows) { const {net, i} = row, t = net.own[i], skin = net.pieces[net.piece[t]].skin, {kind, bone} = spotOf(net.boneOf(t)), name = [skin, kind, bone].join("/"); const place = places.get(name) ?? places.set(name, {name, skin, kind, bone, rows: [], dances: new Set()}).get(name); place.rows.push(row); for (const id of row.dances) place.dances.add(id); }
  return [...places.values()].map(place => { const most = place.rows.reduce((a, b) => b.depth > a.depth ? b : a); return Object.assign(place, {depth: most.depth, dance: most.dance, time: most.time, most}); }).sort((a, b) => b.skin - a.skin || b.depth - a.depth);
}

/** Parts the rows of a search into those that the outfit already had before the edit, from a search of that one, and the new ones. */
export function newer(rows, base) {
  const had = new Map(), pointsOf = ({net, i}) => [0, 1, 2].map(k => net.number0 + net.same[net.corners[net.own[i] * 3 + k]]); for (const row of base) for (const point of pointsOf(row)) had.set(point, Math.max(had.get(point) ?? 0, row.depth));
  const old = [], fresh = []; for (const row of rows) (Math.max(...pointsOf(row).map(point => had.get(point) ?? -1)) >= row.depth - .002 ? old : fresh).push(row); return {old, fresh};
}

/** The triangles of a place for each mesh of the model: what came out, and the cloth that should cover it. */
export function marksOf(model, place) {
  return model.meshes.map(mesh => { const out = new Set(), over = new Set(), points = new Set(); for (const row of place.rows) if (row.net.mesh === mesh) { const {net, i} = row; out.add(net.number[net.own[i]]); over.add(net.number[row.over]); points.add(net.from[i * 3]); points.add(net.from[i * 3 + 1]); points.add(net.from[i * 3 + 2]); }
    const net = place.rows.find(row => row.net.mesh === mesh)?.net; if (net) for (let t = 0; t < net.size; t++) { let own = 0; for (let k = 0; k < 3; k++) if (points.has(net.same[net.corners[t * 3 + k]])) own++; if (own > 1) out.add(net.number[t]); } return {out: [...out], over: [...over].filter(t => !out.has(t))}; });
}

class Net {
  constructor(model, mesh) {
    this.mesh = mesh; this.number0 = model.meshes.indexOf(mesh) * 1e7; this.names = mesh.bones.map(id => model.bones.get(id)?.name ?? ""); const {list, of} = piecesOf(model, mesh), {count} = mesh, points = mesh.positions, lists = mesh.parts, triangles = []; let t = 0;
    for (const part of lists) for (let i = 0; i < part.length; i += 3, t++) if (of[t] >= 0 && part[i] !== part[i + 1] && part[i + 1] !== part[i + 2] && part[i] !== part[i + 2]) triangles.push(part[i], part[i + 1], part[i + 2], of[t], t);
    const size = this.size = triangles.length / 5, corners = this.corners = new Uint32Array(size * 3), piece = this.piece = new Int32Array(size); this.number = new Uint32Array(size); this.pieces = list; for (let i = 0; i < size; i++) { corners.set(triangles.slice(i * 5, i * 5 + 3), i * 3); piece[i] = triangles[i * 5 + 3]; this.number[i] = triangles[i * 5 + 4]; }
    const loose = new Float32Array(count), free = this.free = new Float32Array(count), kinds = this.names.map(name => /_S(_|$|\d)/.test(name) ? swingKind(name) : "other"); for (let i = 0; i < count * 4; i++) { const kind = kinds[mesh.joints[i]]; if (LOOSE.has(kind)) loose[i >> 2] += mesh.weights[i]; if (kind !== "other") free[i >> 2] += mesh.weights[i]; }
    const hanging = new Float32Array(list.length), many = new Float32Array(list.length); for (let i = 0; i < size * 3; i++) { const own = piece[Math.floor(i / 3)]; hanging[own] += loose[corners[i]]; many[own]++; } this.covers = list.map((row, i) => !row.skin && row.area >= COVER && hanging[i] < many[i] / 2); this.inner = list.map(row => row.area >= INNER);
    // Points at the same place of the same piece are one: the net goes on over the seams of the picture.
    const known = new Map(), same = this.same = new Int32Array(count).fill(-1); for (let i = 0; i < size; i++) for (let k = 0; k < 3; k++) { const point = corners[i * 3 + k]; if (same[point] >= 0) continue; const name = `${Math.round(points[point * 3] / 1e-5)},${Math.round(points[point * 3 + 1] / 1e-5)},${Math.round(points[point * 3 + 2] / 1e-5)},${piece[i]}`; if (!known.has(name)) known.set(name, point); same[point] = known.get(name); }
    const edges = new Map(), beside = this.beside = new Int32Array(size * 3).fill(-1); for (let i = 0; i < size; i++) for (let k = 0; k < 3; k++) { const a = same[corners[i * 3 + k]], b = same[corners[i * 3 + (k + 1) % 3]], name = Math.min(a, b) * count + Math.max(a, b), other = edges.get(name); if (other === undefined) edges.set(name, i * 3 + k); else if (other >= 0) { if (list[piece[i]].skin === list[piece[Math.floor(other / 3)]].skin && this.#along(points, i, Math.floor(other / 3))) { beside[i * 3 + k] = Math.floor(other / 3); beside[other] = i; } edges.set(name, -1); } }
    this.at = Float32Array.from(points); this.#samples();
  }

  /** The bone that holds most of a triangle. */
  boneOf(t) { const {mesh, corners} = this, sum = new Map(); for (let k = 0; k < 3; k++) for (let w = 0; w < 4; w++) { const at = corners[t * 3 + k] * 4 + w; sum.set(mesh.joints[at], (sum.get(mesh.joints[at]) ?? 0) + mesh.weights[at]); } return this.names[[...sum].sort((a, b) => b[1] - a[1])[0][0]]; }

  /** Whether two triangles are of one side of the cloth: a hem turns over to the lining, whose outside is the other way. */
  #along(at, t, u) { const a = this.#normal(at, t), b = this.#normal(at, u); return a[0] * b[0] + a[1] * b[1] + a[2] * b[2] > .2 * Math.hypot(...a) * Math.hypot(...b); }

  /** Where a triangle faces in the pose that was looked at last. */
  wayOf(t) { return this.#normal(this.at, t); }

  #normal(at, t) { const {corners} = this, a = corners[t * 3] * 3, b = corners[t * 3 + 1] * 3, c = corners[t * 3 + 2] * 3, x = at[b] - at[a], y = at[b + 1] - at[a + 1], z = at[b + 2] - at[a + 2], u = at[c] - at[a], v = at[c + 1] - at[a + 1], w = at[c + 2] - at[a + 2]; return [y * w - z * v, z * u - x * w, x * v - y * u]; }

  /** The places to follow: the points and the middles of triangles that have cloth over them. */
  #samples() {
    const {size, corners, piece, same, pieces, at} = this, cells = new Map(), key = (x, y, z) => ((x + 512) * 1024 + y + 512) * 1024 + z + 512, outward = new Map();
    for (let t = 0; t < size; t++) { const n = this.#normal(at, t); for (let k = 0; k < 3; k++) { const point = same[corners[t * 3 + k]], sum = outward.get(point); if (sum) { sum[0] += n[0]; sum[1] += n[1]; sum[2] += n[2]; } else outward.set(point, [...n]); }
      if (!this.covers[piece[t]]) continue; const low = [0, 0, 0], high = [0, 0, 0]; for (let r = 0; r < 3; r++) { const a = at[corners[t * 3] * 3 + r], b = at[corners[t * 3 + 1] * 3 + r], c = at[corners[t * 3 + 2] * 3 + r]; low[r] = Math.floor(Math.min(a, b, c) / CELL); high[r] = Math.floor(Math.max(a, b, c) / CELL); } if (high.some((v, r) => v - low[r] > 40)) continue;
      for (let x = low[0]; x <= high[0]; x++) for (let y = low[1]; y <= high[1]; y++) for (let z = low[2]; z <= high[2]; z++) { const name = key(x, y, z), row = cells.get(name); if (row) row.push(t); else cells.set(name, [t]); } }
    // The layers of a skirt swing through one another in the game as well: only what goes with the body is looked at.
    const samples = [], add = (a, b, c, t, place, way) => { const own = piece[t]; if (!this.inner[own] || this.free[a] + this.free[b] + this.free[c] > 1) return; const long = Math.hypot(...way); if (!(long > 1e-14)) return; for (let r = 0; r < 3; r++) way[r] /= long; const over = this.#above(cells, key, place, way, own); if (over.length) samples.push({a, b, c, t, over}); }, done = new Set();
    for (let t = 0; t < size; t++) { const [a, b, c] = corners.subarray(t * 3, t * 3 + 3); for (const point of [a, b, c]) { const one = same[point]; if (done.has(one)) continue; done.add(one); add(one, one, one, t, [at[one * 3], at[one * 3 + 1], at[one * 3 + 2]], outward.get(one)); }
      add(a, b, c, t, [0, 1, 2].map(r => (at[a * 3 + r] + at[b * 3 + r] + at[c * 3 + r]) / 3), this.#normal(at, t)); }
    this.count = samples.length; this.from = new Uint32Array(this.count * 3); this.own = new Int32Array(this.count); this.over = new Int32Array(this.count * LAYERS).fill(-1); this.way = new Int8Array(this.count * LAYERS); this.now = new Int32Array(this.count * LAYERS);
    samples.forEach(({a, b, c, t, over}, i) => { this.from.set([a, b, c], i * 3); this.own[i] = t; over.slice(0, LAYERS).forEach(({t, way}, k) => { this.over[i * LAYERS + k] = t; this.way[i * LAYERS + k] = way; }); }); this.now.set(this.over);
    const used = new Uint8Array(this.at.length / 3); for (let t = 0; t < size; t++) if (this.inner[piece[t]]) for (let k = 0; k < 3; k++) used[corners[t * 3 + k]] = 1; this.used = Uint32Array.from(used.keys()).filter(i => used[i]); this.most = new Float32Array(this.count); this.wait = new Int32Array(this.count);
  }

  /** The cloths over a place, the nearest first: one triangle for each piece. */
  #above(cells, key, from, way, own) {
    const {piece} = this, found = new Map(), seen = new Set(); let last = NaN;
    for (let far = 0; far <= REACH; far += CELL / 2) { const name = key(Math.floor((from[0] + way[0] * far) / CELL), Math.floor((from[1] + way[1] * far) / CELL), Math.floor((from[2] + way[2] * far) / CELL)); if (name === last) continue; last = name;
      for (const t of cells.get(name) ?? []) { if (piece[t] === own || seen.has(t)) continue; seen.add(t); const hit = this.#hit(from, way, t); if (hit && hit.far < REACH && hit.far > LEAST && !(found.get(piece[t])?.far <= hit.far)) found.set(piece[t], {t, ...hit}); } }
    return [...found.values()].sort((a, b) => a.far - b.far);
  }
  #hit(from, way, t) {
    const {at, corners} = this, a = corners[t * 3] * 3, b = corners[t * 3 + 1] * 3, c = corners[t * 3 + 2] * 3, e = [0, 1, 2].map(r => at[b + r] - at[a + r]), f = [0, 1, 2].map(r => at[c + r] - at[a + r]), q = [way[1] * f[2] - way[2] * f[1], way[2] * f[0] - way[0] * f[2], way[0] * f[1] - way[1] * f[0]], d = e[0] * q[0] + e[1] * q[1] + e[2] * q[2]; if (Math.abs(d) < 1e-14) return null;
    const s = [0, 1, 2].map(r => from[r] - at[a + r]), u = (s[0] * q[0] + s[1] * q[1] + s[2] * q[2]) / d; if (u < 0 || u > 1) return null; const w = [s[1] * e[2] - s[2] * e[1], s[2] * e[0] - s[0] * e[2], s[0] * e[1] - s[1] * e[0]], v = (way[0] * w[0] + way[1] * w[1] + way[2] * w[2]) / d; if (v < 0 || u + v > 1) return null;
    return {far: (f[0] * w[0] + f[1] * w[1] + f[2] * w[2]) / d, way: d < 0 ? 1 : -1}; // Whether the cloth shows its own outside to where the place looks.
  }

  look(matrices, found) {
    const {at, used, mesh, count, from, over, now, way, near} = this, {joints, weights, positions} = mesh;
    for (const point of used) { let x = 0, y = 0, z = 0; const p = positions[point * 3], q = positions[point * 3 + 1], r = positions[point * 3 + 2]; for (let k = 0; k < 4; k++) { const weight = weights[point * 4 + k]; if (!weight) continue; const m = joints[point * 4 + k] * 16; x += weight * (matrices[m] * p + matrices[m + 4] * q + matrices[m + 8] * r + matrices[m + 12]); y += weight * (matrices[m + 1] * p + matrices[m + 5] * q + matrices[m + 9] * r + matrices[m + 13]); z += weight * (matrices[m + 2] * p + matrices[m + 6] * q + matrices[m + 10] * r + matrices[m + 14]); } at[point * 3] = x; at[point * 3 + 1] = y; at[point * 3 + 2] = z; }
    for (let i = 0; i < count; i++) { const a = from[i * 3] * 3, b = from[i * 3 + 1] * 3, c = from[i * 3 + 2] * 3, x = (at[a] + at[b] + at[c]) / 3, y = (at[a + 1] + at[b + 1] + at[c + 1]) / 3, z = (at[a + 2] + at[b + 2] + at[c + 2]) / 3; let least = Infinity, which = -1;
      for (let k = 0; k < LAYERS && over[i * LAYERS + k] >= 0; k++) { const depth = this.#outside(x, y, z, i * LAYERS + k) * way[i * LAYERS + k]; if (Number.isNaN(depth)) { least = -1; break; } if (depth < least) { least = depth; which = k; } if (least < OUT) break; }
      if (least < OUT || least > FAR || least < this.most[i] + .0005 || this.wait[i]-- > 0) continue;
      if (this.#seen(i, x, y, z, least)) { this.most[i] = least; found(this, i, least, now[i * LAYERS + which], way[i * LAYERS + which]); } else this.wait[i] = WAIT; }
  }

  /** Whether a place really shows: nothing is over it, and the cloth is right under it. */
  #seen(i, x, y, z, depth) {
    const {at, corners, size, piece, own, inner} = this, mine = piece[own[i]], n = this.#normal(at, own[i]), long = Math.hypot(...n); if (!(long > 1e-14)) return false; const u = n[0] / long, v = n[1] / long, w = n[2] / long, deep = depth * 4 + .001; let under = false;
    for (let t = 0; t < size; t++) { if (!inner[piece[t]] || piece[t] === mine) continue; const a = corners[t * 3] * 3, ax = at[a] - x, ay = at[a + 1] - y, az = at[a + 2] - z; if (ax * ax + ay * ay + az * az > .01) continue;
      const b = corners[t * 3 + 1] * 3, c = corners[t * 3 + 2] * 3, ex = at[b] - at[a], ey = at[b + 1] - at[a + 1], ez = at[b + 2] - at[a + 2], fx = at[c] - at[a], fy = at[c + 1] - at[a + 1], fz = at[c + 2] - at[a + 2], qx = v * fz - w * fy, qy = w * fx - u * fz, qz = u * fy - v * fx, d = ex * qx + ey * qy + ez * qz; if (Math.abs(d) < 1e-14) continue;
      const p = -(ax * qx + ay * qy + az * qz) / d; if (p < 0 || p > 1) continue; const rx = -(ay * ez - az * ey), ry = -(az * ex - ax * ez), rz = -(ax * ey - ay * ex), r = (u * rx + v * ry + w * rz) / d; if (r < 0 || p + r > 1) continue; const far = (fx * rx + fy * ry + fz * rz) / d;
      if (far > LEAST && far < REACH) return false; if (far < 0 && far > -deep && this.covers[piece[t]] && !under) { const m = this.#normal(at, t); const turned = (m[0] * u + m[1] * v + m[2] * w) / Math.hypot(...m); under = turned > .25 && -far * turned < depth * 1.3 + .001; } } // A cloth that faces the other way is the far side of a skirt or a sleeve.
    return under;
  }

  /** How far a place is outside of a cloth (less than 0: inside), and not a number beside its edge. */
  #outside(x, y, z, place) {
    const {now, at, corners, beside} = this; let t = now[place], best = Infinity, edge = -1, before = -1;
    for (let steps = 0; steps < 24; steps++) {
      const a = corners[t * 3] * 3, b = corners[t * 3 + 1] * 3, c = corners[t * 3 + 2] * 3, ax = at[a], ay = at[a + 1], az = at[a + 2], ex = at[b] - ax, ey = at[b + 1] - ay, ez = at[b + 2] - az, fx = at[c] - ax, fy = at[c + 1] - ay, fz = at[c + 2] - az, px = x - ax, py = y - ay, pz = z - az;
      // The nearest place of the triangle, by the seven regions around it.
      const ee = ex * ex + ey * ey + ez * ez, ef = ex * fx + ey * fy + ez * fz, ff = fx * fx + fy * fy + fz * fz, pe = px * ex + py * ey + pz * ez, pf = px * fx + py * fy + pz * fz, det = ee * ff - ef * ef; let u, v, side = -1;
      if (det > 1e-18) { u = (ff * pe - ef * pf) / det; v = (ee * pf - ef * pe) / det; } else { u = v = 0; side = 0; }
      if (side < 0 && (u < 0 || v < 0 || u + v > 1)) { let least = Infinity, s, d, qu, qv; // On one of the three edges.
        s = ee ? Math.min(1, Math.max(0, pe / ee)) : 0; d = (px - s * ex) ** 2 + (py - s * ey) ** 2 + (pz - s * ez) ** 2; least = d; qu = s; qv = 0; side = 0;
        const gx = fx - ex, gy = fy - ey, gz = fz - ez, gg = gx * gx + gy * gy + gz * gz; s = gg ? Math.min(1, Math.max(0, ((px - ex) * gx + (py - ey) * gy + (pz - ez) * gz) / gg)) : 0; d = (px - ex - s * gx) ** 2 + (py - ey - s * gy) ** 2 + (pz - ez - s * gz) ** 2; if (d < least) { least = d; qu = 1 - s; qv = s; side = 1; }
        s = ff ? Math.min(1, Math.max(0, pf / ff)) : 0; d = (px - s * fx) ** 2 + (py - s * fy) ** 2 + (pz - s * fz) ** 2; if (d < least) { least = d; qu = 0; qv = s; side = 2; } u = qu; v = qv; }
      const dx = px - u * ex - v * fx, dy = py - u * ey - v * fy, dz = pz - u * ez - v * fz, far = dx * dx + dy * dy + dz * dz; if (far >= best - 1e-14 && steps) { t = before; break; } best = far; edge = side; before = t; if (side < 0) break;
      const next = beside[t * 3 + side]; if (next < 0) { now[place] = t; return NaN; } t = next; }
    now[place] = t = before; const n = this.#normal(at, t), long = Math.hypot(...n); if (!(long > 1e-14)) return -1; const a = corners[t * 3] * 3; return ((x - at[a]) * n[0] + (y - at[a + 1]) * n[1] + (z - at[a + 2]) * n[2]) / long;
  }
}

// ---- Repair ----

const MORE = .0012; // Metres: what stays between the cloth and what was outside of it.
export const DEEP = .012, MOST = .015; // Metres: what comes out farther cannot be covered by more room, and the most room for a place.

/** Which pieces of cloth move together with ``over`` when ``under`` comes out through it: all that hang together with it, but not the one beneath. */
function company(net, over, under) {
  net.near ??= (() => { const owners = new Map(), near = net.pieces.map((row, i) => new Set(row.on !== null ? [row.on] : [])); net.pieces.forEach((row, i) => { if (row.on !== null) near[row.on].add(i); }); const at = net.mesh.original ?? net.mesh.positions;
    for (let t = 0; t < net.size; t++) { const piece = net.piece[t]; if (net.pieces[piece].skin) continue; for (let k = 0; k < 3; k++) { const point = net.corners[t * 3 + k], name = `${Math.round(at[point * 3] / 1e-5)},${Math.round(at[point * 3 + 1] / 1e-5)},${Math.round(at[point * 3 + 2] / 1e-5)}`, all = owners.get(name); if (!all) owners.set(name, new Set([piece])); else if (!all.has(piece)) { for (const other of all) { near[other].add(piece); near[piece].add(other); } all.add(piece); } } } return near; })();
  const out = new Set([over]), rest = [over]; while (rest.length) for (const next of net.near[rest.pop()]) if (next !== under && !out.has(next) && !net.pieces[next].skin) { out.add(next); rest.push(next); } return [...out].sort((a, b) => a - b);
}

/** Finds how much room the cloth over the ``rows`` of a search needs so that they stay beneath it in the worst moments of that search. Each place is
 *  tried by itself and counts only when it gets better and nothing else comes out for it. Gives rows for ``widen``; the model is left as it was. */
export async function room(model, {rows: bad, frames, covers}, {pause = async () => {}, rounds = 6} = {}) {
  const before = model.meshes.map(mesh => mesh.positions.slice()), groups = new Map(); let kept = [], last = performance.now(), number = 0;
  for (const row of bad) { const {net, i, over} = row, name = [net.number0, net.piece[net.own[i]], net.piece[over], spotOf(net.boneOf(net.own[i])).bone].join("/"); if (groups.has(name)) groups.get(name).push(row); else groups.set(name, [row]); }
  const lay = rows => { model.meshes.forEach((mesh, i) => mesh.positions.set(before[i])); widen(model, rows); };
  for (const group of [...groups.values()].sort((a, b) => b.length - a.length)) { number++; const rows = group.filter(row => row.depth <= DEEP && row.net.piece[row.over] !== row.net.piece[row.net.own[row.i]]); if (!rows.length) continue;
    const {net} = rows[0], under = net.piece[net.own[rows[0].i]], family = company(net, net.piece[rows[0].over], under), at = new Map(), wanted = new Set(rows.map(row => row.i)), was = new Map(), moments = [...new Set(rows.map(row => row.frame))].map(name => frames.get(name)).filter(Boolean); let first = 0, least = Infinity, best = null;
    const ask = () => [...kept, {mesh: model.meshes.indexOf(net.mesh), pieces: family.map(i => net.pieces[i].id), at: [...at].flatMap(([point, by]) => [point, Math.round(by * 1e4)])}];
    for (let round = 0; round <= rounds; round++) { const need = new Map(); lay(round ? ask() : kept);
      for (const {held} of moments) { for (const [i, {matrices, now}] of held.entries()) { const own = covers.meshes[i]; own.now.set(now); own.most.fill(0); own.wait.fill(0); own.look(matrices, (_, sample, depth, over, way) => { const name = own.number0 + sample; if (!round) was.set(name, Math.max(was.get(name) ?? 0, depth)); const aim = own === net && wanted.has(sample); if (!aim && (!round || depth < (was.get(name) ?? 0) + .0005)) return; const old = need.get(name); if (!old || depth > old.depth) need.set(name, {own, sample, depth, over, way, aim}); }); }
        if (performance.now() - last > 30) { await pause((number - 1 + round / (rounds + 1)) / groups.size); last = performance.now(); } }
      let sum = 0; for (const {depth} of need.values()) sum += Math.min(depth, DEEP); if (!round) first = sum; else if (sum < least - 1e-6) { least = sum; best = ask(); } if (!sum) break;
      const more = new Map(); for (const {own, sample, depth, over, way, aim} of need.values()) if (aim && depth <= DEEP && family.includes(own.piece[over])) for (let k = 0; k < 3; k++) { const point = own.same[own.corners[over * 3 + k]], by = (depth + (round ? .0004 : MORE)) * way; if (!(Math.abs(more.get(point) ?? 0) >= Math.abs(by))) more.set(point, by); }
      if (!more.size) break; for (const [point, by] of more) at.set(point, Math.max(-MOST, Math.min(MOST, (at.get(point) ?? 0) + by))); }
    if (best && least < first * .7) kept = best; }
  model.meshes.forEach((mesh, i) => mesh.positions.set(before[i])); return kept;
}

/** Where a place is and from where it is seen best, as the turn of a level camera. ``actor`` stands as in that moment. */
export function sight({net, i}, actor, part) { net.look(actor.matrices(part, net.mesh), () => {}); const [x, , z] = net.wayOf(net.own[i]); return {yaw: Math.atan2(-x, z), at: [0, 1, 2].map(r => [0, 1, 2].reduce((sum, k) => sum + net.at[net.from[i * 3 + k] * 3 + r] / 3, 0))}; }
