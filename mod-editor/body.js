// SPDX-License-Identifier: AGPL-3.0-or-later
// The body of one character against another's.
//
// The bones say how tall somebody is and how long the arms are, but not how wide: the chest, the waist, the hips and the
// legs of the characters differ on the same bones. Nearly all of them own some outfits in the same cut, which the game
// has fitted to each by hand. The difference between two of those is the difference between the two bodies.
import {BODY, multiply} from "./model.js";

/** Outfits in the same cut for nearly everybody: a swimsuit, which lies on the body everywhere, and a stage outfit. */
const COMMON = ["mizg-00", "idol-02"];
const NEAR = .015, FAR = .1, FADE = .02, LAY = .03, FINE = .004; // Metres.
const SAME = 1e-5, APART = .06, STRAY = .02; // The same place of the pictures; further than this in space is another part; a move this far from those of most neighbours is a mistake.
const ARM = /^(Neck|(Left|Right)(Shoulder|Arm|ForeArm|Hand).*)$/, SLEEVE = .01; // Metres. A sleeve that stands off the arm is cut alike for everybody, so only what lies on the skin follows the arm.
const TRUNK = /^(Spine\d?|(Left|Right)Bust.*)$/, HANG = .1; // Cloth that hangs from the trunk rests on what is above it, so that height counts little.

/** The files to compare, as pairs of the giver and the wearer. When both have the outfit itself, that is the best pair. */
export function commonFiles({kind, asset, donor}) {
  const [own, other] = [asset, donor ?? ""].map(name => name.split("-")[0]); if (kind !== "body" || !donor || own === other) return [];
  return [...new Set([donor.slice(other.length + 1), ...COMMON])].map(outfit => [`mdl_chr_${other}-${outfit}_body`, `mdl_chr_${own}-${outfit}_body`]);
}

/** Where the points of a mesh stand on the present bones, and how each is turned there (9 numbers, column by column). */
export function standing(model, mesh = model.meshes[0]) {
  const world = model.world(), all = mesh.bind.map((bind, i) => multiply(world.get(mesh.bones[i]) ?? bind, bind)), points = new Float32Array(mesh.count * 3), turns = new Float32Array(mesh.count * 9);
  for (let i = 0; i < mesh.count; i++) for (let k = i * 4; k < i * 4 + 4; k++) { const part = mesh.weights[k]; if (!part) continue; const m = all[mesh.joints[k]], x = mesh.positions[i * 3], y = mesh.positions[i * 3 + 1], z = mesh.positions[i * 3 + 2];
    for (let r = 0; r < 3; r++) { points[i * 3 + r] += part * (m[r] * x + m[4 + r] * y + m[8 + r] * z + m[12 + r]); for (let c = 0; c < 3; c++) turns[i * 9 + c * 3 + r] += part * m[c * 4 + r]; } }
  return {points, turns};
}

/** How much of each point hangs on bones of the body, not on those of a skirt or a ribbon; or on those of one part of the body. */
function onBody(model, mesh, of = BODY) { const body = mesh.bones.map(id => of.test(model.bones.get(id)?.name ?? "")), out = new Float32Array(mesh.count); for (let k = 0; k < mesh.count * 4; k++) if (body[mesh.joints[k]]) out[k >> 2] += mesh.weights[k]; return out; }

const cellOf = (x, y, z) => (x * 73856093 ^ y * 19349663 ^ z * 83492791) >>> 0;
class Grid {
  constructor(size) { this.size = size; this.cells = new Map(); }
  add(i, x, y, z) { const key = cellOf(Math.floor(x / this.size), Math.floor(y / this.size), Math.floor(z / this.size)), cell = this.cells.get(key); if (cell) cell.push(i); else this.cells.set(key, [i]); }
  near(x, y, z) { const out = [], seen = new Set(), [a, b, c] = [x, y, z].map(v => Math.floor(v / this.size)); for (let i = -1; i < 2; i++) for (let j = -1; j < 2; j++) for (let k = -1; k < 2; k++) { const key = cellOf(a + i, b + j, c + k); if (!seen.has(key)) { seen.add(key); const cell = this.cells.get(key); if (cell) out.push(...cell); } } return out; }
}
const sameUv = (a, b) => a.count === b.count && a.uv.every((v, i) => Math.abs(v - b.uv[i]) < 1e-3);

/** The point of ``b`` for every point of ``a``: the one at the same place of the pictures. -1 where the cut differs.
 *  The place in the pictures decides. Space only chooses between places that are the same, as on the two halves of a mirrored picture, and keeps
 *  out a point too far off to be the same part. The nearest in space among nearby places let a point where two bodies differ most, as on a chest,
 *  take a neighbour of its own partner, and the triangles between them folded flat or over. */
export function partners(a, from, b, to) {
  if (sameUv(a, b)) return Int32Array.from({length: a.count}, (_, i) => i); const grid = new Grid(.004); for (let i = 0; i < b.count; i++) grid.add(i, b.uv[i * 2], b.uv[i * 2 + 1], 0);
  return Int32Array.from({length: a.count}, (_, i) => { let best = -1, close = Infinity, least = Infinity; for (const j of grid.near(a.uv[i * 2], a.uv[i * 2 + 1], 0)) {
    const off = Math.max(Math.abs(a.uv[i * 2] - b.uv[j * 2]), Math.abs(a.uv[i * 2 + 1] - b.uv[j * 2 + 1])); if (off > .002) continue;
    const d = Math.hypot(from[i * 3] - to[j * 3], from[i * 3 + 1] - to[j * 3 + 1], from[i * 3 + 2] - to[j * 3 + 2]); if (d >= APART) continue;
    if (off < close - SAME) { close = off; least = d; best = j; } else if (off <= close + SAME && d < least) { least = d; best = j; } } return best; });
}

/** Takes the partner from a point that would go elsewhere than most points it shares an edge with: on a hand, a partner on another finger. */
function dropStrays(mesh, from, to, partner) {
  const edges = new Uint16Array(mesh.count), odd = new Uint16Array(mesh.count), move = (i, r) => to[partner[i] * 3 + r] - from[i * 3 + r];
  for (const part of mesh.parts) for (let t = 0; t < part.length; t += 3) for (let k = 0; k < 3; k++) { const ends = [part[t + k], part[t + (k + 1) % 3]], [i, j] = ends; if (partner[i] < 0 || partner[j] < 0) continue; const far = Math.hypot(move(i, 0) - move(j, 0), move(i, 1) - move(j, 1), move(i, 2) - move(j, 2)) > STRAY; for (const n of ends) { edges[n]++; if (far) odd[n]++; } }
  odd.forEach((count, i) => { if (count * 2 > edges[i]) partner[i] = -1; });
}

/** The difference between two bodies as one smooth field: what lies at the same place moves in the same way, whether it is
 *  the shirt or the jacket over it. Separate rules for the layers of an outfit would push one through the other. */
class Field {
  constructor(at, by) {
    this.at = at; const count = at.length / 3, fine = new Grid(NEAR); this.wide = new Grid(LAY); this.far = new Grid(FAR); for (let i = 0; i < count; i++) for (const grid of [fine, this.wide, this.far]) grid.add(i, at[i * 3], at[i * 3 + 1], at[i * 3 + 2]);
    this.by = new Float32Array(by.length); for (let i = 0; i < count; i++) { let sum = 0; for (const j of fine.near(at[i * 3], at[i * 3 + 1], at[i * 3 + 2])) { const w = Math.exp(-((this.#away(j, at[i * 3], at[i * 3 + 1], at[i * 3 + 2]) / LAY) ** 2)); sum += w; for (let r = 0; r < 3; r++) this.by[i * 3 + r] += w * by[j * 3 + r]; } for (let r = 0; r < 3; r++) this.by[i * 3 + r] /= sum; }
  }
  #away(j, x, y, z) { return Math.hypot(this.at[j * 3] - x, this.at[j * 3 + 1] - y, this.at[j * 3 + 2] - z); }
  /** The move at the nearest part of the body, and how far that is. */
  over(x, y, z) {
    const best = []; for (const grid of [this.wide, this.far]) { for (const j of grid.near(x, y, z)) { const d = this.#away(j, x, y, z); if (best.length < 8 || d < best[7][0]) { best.push([d, j]); best.sort((a, b) => a[0] - b[0]); if (best.length > 8) best.pop(); } } if (best.length === 8 && best[7][0] <= grid.size) break; if (grid === this.wide) best.length = 0; }
    const move = [0, 0, 0]; if (!best.length) return [move, Infinity]; let sum = 0; for (const [d, j] of best) { const w = 1 / Math.max(d, 1e-4) ** 2; sum += w; for (let r = 0; r < 3; r++) move[r] += w * this.by[j * 3 + r]; } return [move.map(v => v / sum), best[0][0]];
  }
  /** The move of the place from which cloth at a point hangs down. */
  above(x, y, z) {
    const {at, by} = this, far = [], move = [0, 0, 0]; let least = 9, sum = 0; for (let j = 0; j < at.length; j += 3) { const up = at[j + 1] - y, d = Math.abs(at[j]) > .25 || up > .35 ? 9 : Math.hypot(at[j] - x, at[j + 2] - z) + (up > 0 ? HANG * up : -up); far.push(d); if (d < least) least = d; }
    const width = 2 * Math.max(FINE, least); far.forEach((d, n) => { if (d > least + .012 || d >= 9) return; const w = Math.exp(-((d / width) ** 2)); sum += w; for (let r = 0; r < 3; r++) move[r] += w * by[n * 3 + r]; }); return sum ? move.map(v => v / sum) : move;
  }
}

/** Cloth on the trunk with bones of its own, for example a tie or the front of an open jacket: how much of each point is
 *  of such a part, and the move of the place it hangs on. */
function hanging(model, mesh, points, field) {
  const out = [], names = mesh.bones.map(id => model.bones.get(id));
  for (const bone of model.bones.values()) { const parent = model.bones.get(bone.parent); if (!parent || !TRUNK.test(parent.name) || BODY.test(bone.name)) continue;
    const inside = names.map(row => { for (let up = row; up; up = model.bones.get(up.parent)) if (up === bone) return true; return false; }); if (!inside.includes(true)) continue; const part = new Float32Array(mesh.count); for (let k = 0; k < mesh.count * 4; k++) if (inside[mesh.joints[k]]) part[k >> 2] += mesh.weights[k];
    let seam = [...part.keys()].filter(i => part[i] > .15 && part[i] < .85); if (seam.length < 4) seam = [...part.keys()].filter(i => part[i] > .15); if (seam.length < 4) continue; const every = Math.max(1, Math.floor(seam.length / 60)), move = [0, 0, 0]; let count = 0;
    for (let s = 0; s < seam.length; s += every, count++) field.above(...points.subarray(seam[s] * 3, seam[s] * 3 + 3)).forEach((v, r) => { move[r] += v; }); out.push({bone, parent, part, move: move.map(v => v / count)}); }
  return out;
}

/** What the body of the wearer adds to ``model``, which stands on the bones of the wearer already: a move for each point,
 *  and for the first bones of hanging cloth. ``pairs``: [an outfit of the giver, the same outfit of the wearer] as models. */
export function compareBodies(model, pairs) {
  const [mesh] = model.meshes, at = [], by = [], moves = new Float32Array(mesh.count * 3), hangs = []; let whole = null;
  for (const [giver, wearer] of pairs) { giver.reset(); wearer.reset(); giver.fit(wearer); const [a] = giver.meshes, [b] = wearer.meshes, from = standing(giver).points, to = standing(wearer).points, partner = partners(a, from, b, to), body = onBody(giver, a);
    let found = 0; for (const j of partner) if (j >= 0) found++; if (found < a.count * .6) continue; // Another cut under the same name.
    if (sameUv(mesh, a) && found > a.count * .95) { dropStrays(a, from, to, partner); whole = {to, partner, wearer}; break; } // The outfit itself: the game has made it for the wearer. One whose cut differs in places is a sample like the others: point by point it folded.
    for (let i = 0; i < a.count; i++) if (partner[i] >= 0 && body[i] > .5) for (let r = 0; r < 3; r++) { at.push(from[i * 3 + r]); by.push(to[partner[i] * 3 + r] - from[i * 3 + r]); } }
  if (!whole && !at.length) return null; let {points, turns} = standing(model), wanted;
  if (whole) { for (const bone of model.bones.values()) { const other = whole.wearer.byName.get(bone.name); if (other && !BODY.test(bone.name) && model.bones.has(bone.parent) && !/^Geo_/.test(bone.name)) { hangs.push([bone.name, {x: other.p.x - bone.p.x, y: other.p.y - bone.p.y, z: other.p.z - bone.p.z}]); bone.p = {...other.p}; } }
    ({points, turns} = standing(model)); const {to, partner} = whole, place = i => [...points.subarray(i * 3, i * 3 + 3)], move = i => [0, 1, 2].map(r => to[partner[i] * 3 + r] - points[i * 3 + r]), sure = [...partner.keys()].filter(i => partner[i] >= 0);
    // A point without a partner goes where its neighbours go. Left behind, it stood up to 6 cm inside a larger chest, where the partner is too far off to be taken.
    const near = sure.length < mesh.count && new Field(Float32Array.from(sure.flatMap(place)), sure.flatMap(move)); wanted = i => partner[i] >= 0 ? move(i) : near.over(...place(i))[0]; }
  else { const field = new Field(Float32Array.from(at), by), share = onBody(model, mesh), arm = onBody(model, mesh, ARM), world = model.world(), high = name => world.get(model.byName.get(name)?.id)?.[13] ?? 1, low = high("Spine"), full = Math.max(low + .01, high("Spine1")), parts = hanging(model, mesh, points, field);
    for (const {bone, parent, move} of parts) { const m = world.get(parent.id), into = c => (m[c * 4] * move[0] + m[c * 4 + 1] * move[1] + m[c * 4 + 2] * move[2]) / (m[c * 4] ** 2 + m[c * 4 + 1] ** 2 + m[c * 4 + 2] ** 2); hangs.push([bone.name, {x: into(0), y: into(1), z: into(2)}]); }
    // On the trunk all layers follow the body in full. Below the waist a skirt that stands off keeps its own cut, and so does a sleeve.
    wanted = i => { const [x, y, z] = points.subarray(i * 3, i * 3 + 3), own = parts.filter(row => row.part[i] > 0); if (share[i] < .01 && !own.length) return null; const [move, away] = field.over(x, y, z), keep = (share[i] - arm[i]) * Math.max(Math.exp(-((away / FADE) ** 2)), Math.min(1, Math.max(0, (y - low) / (full - low)))) + arm[i] * Math.exp(-((away / SLEEVE) ** 2)), out = move.map(v => v * keep);
      for (const row of own) if (Math.hypot(...move) > Math.hypot(...row.move)) for (let r = 0; r < 3; r++) out[r] += (move[r] - row.move[r]) * row.part[i]; return out; }; } // It lies on the body rather than hanging from it.
  for (let i = 0; i < mesh.count; i++) { const move = wanted(i); if (!move) continue; const [u, v, w] = move; // Back from where the point stands to where it is in the file.
    const [a, b, c, d, e, f, g, h, k] = turns.subarray(i * 9, i * 9 + 9), size = a * (e * k - f * h) - d * (b * k - c * h) + g * (b * f - c * e); if (Math.abs(size) < 1e-6) continue;
    moves[i * 3] = (u * (e * k - f * h) + v * (g * f - d * k) + w * (d * h - g * e)) / size; moves[i * 3 + 1] = (u * (h * c - b * k) + v * (a * k - g * c) + w * (g * b - a * h)) / size; moves[i * 3 + 2] = (u * (b * f - e * c) + v * (d * c - a * f) + w * (a * e - d * b)) / size; }
  return {moves, hangs, whole: Boolean(whole)};
}

/** Compares the bodies for a recipe. ``fetchFile`` gives a file by its name; ``compare`` runs compareBodies on pairs of files.
 *  Null when the two own no outfit in the same cut. When both own this outfit itself, no other file is needed. */
export async function bodyFor(recipe, fetchFile, compare) {
  const [first, ...others] = commonFiles(recipe), both = pair => Promise.all(pair.map(fetchFile)).then(files => [files], () => []); if (!first) return null;
  const own = await both(first), exact = own.length ? await compare(own) : null; if (exact?.whole) return exact;
  const pairs = [...own, ...(await Promise.all(others.map(both))).flat()]; return pairs.length ? compare(pairs) : null;
}
