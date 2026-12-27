// SPDX-License-Identifier: AGPL-3.0-or-later
// The pieces of an outfit, and leaving some of them out. A piece is what touches and shares one outline colour:
// the artists gave each part of the cloth its own, so a jacket, a belt or a ribbon comes apart even where the points are joined.
import {isSkin, outlines, swingKind} from "./model.js";

const CELL = .03, NEAR = .008; // Metres: the grid of the search, and how close a button lies to its cloth.
const TURNS = 240, ROW = .01, SPOTS = 12; // The view around the trunk: directions, height of a row, and how many cells count as nothing.

/** ``list``: the pieces, the largest first, each {id, triangles, area, skin, texel, bone, on, joined}; ``of``: the place in the list for each triangle.
 *  ``id`` is the lowest point of the piece, so it is the same whenever the same file is opened. ``on`` is the piece that a small one sits on. */
export function piecesOf(model, mesh) {
  if (mesh.pieces) return mesh.pieces; if (!mesh.colors || !mesh.uv || !mesh.weights) return mesh.pieces = {list: [], of: [], triangles: [], points: mesh.positions}; outlines(mesh); const {owner, ranges} = mesh.cloth, points = mesh.original ?? mesh.positions, all = mesh.whole ??= mesh.parts, found = new Map(), triangles = []; let first = 0;
  for (const part of all) { const range = ranges.find(row => row.part === part); for (let i = 0; i < part.length; i += 3) { const corners = [part[i], part[i + 1], part[i + 2]], [a, b, c] = corners.map(point => owner[point]), id = b === c ? b : a, flat = corners[0] === corners[1] || corners[1] === corners[2]; triangles.push({corners, id, mixed: a !== b || b !== c, area: flat ? 0 : range?.areas[i / 3] ?? 0, texel: range ? [...range.before.subarray(i / 3 * 4, i / 3 * 4 + 3)] : [128, 128, 128]}); } first += part.length / 3; }
  const lowest = new Map(); owner.forEach((id, point) => { if (!lowest.has(id)) lowest.set(id, point); });
  triangles.forEach((row, t) => { if (!row.area) return; let piece = found.get(row.id); if (!piece) found.set(row.id, piece = {id: lowest.get(row.id), triangles: [], area: 0, bare: 0, sum: [0, 0, 0], bones: new Map(), on: null, joined: false}); piece.triangles.push(t); piece.area += row.area; if (isSkin(...row.texel)) piece.bare += row.area; row.texel.forEach((v, k) => { piece.sum[k] += v * row.area; });
    for (const point of row.corners) { let most = 0; for (let k = 1; k < 4; k++) if (mesh.weights[point * 4 + k] > mesh.weights[point * 4 + most]) most = k; const name = model.bones.get(mesh.bones[mesh.joints[point * 4 + most]])?.name ?? ""; piece.bones.set(name, (piece.bones.get(name) ?? 0) + row.area / 3); } });
  const list = [...found.values()].sort((a, b) => b.area - a.area), place = new Map(list.map((piece, i) => [piece.id, i])), of = Int32Array.from(triangles, row => row.area ? place.get(lowest.get(row.id)) : -1);
  for (const piece of list) { piece.skin = piece.bare > piece.area / 2; piece.texel = piece.sum.map(v => Math.round(v / piece.area)); piece.bone = [...piece.bones].sort((a, b) => b[1] - a[1])[0][0]; delete piece.sum; }
  for (const row of triangles) if (row.mixed && row.area) for (const point of row.corners) { const piece = found.get(owner[point]); if (piece) piece.joined = true; }
  const spots = new Map(); for (let i = 0; i < mesh.count; i++) { const name = [0, 1, 2].map(k => points[i * 3 + k].toFixed(5)).join(), old = spots.get(name); if (old === undefined) spots.set(name, owner[i]); else if (old !== owner[i]) for (const id of [old, owner[i]]) if (found.has(id)) found.get(id).joined = true; }
  sit(points, triangles, list, of); return mesh.pieces = {list, of, triangles, points};
}

/** Finds for each small piece the larger one it lies on. */
function sit(points, triangles, list, of) {
  const cells = new Map(), corner = (point, k) => points[point * 3 + k]; triangles.forEach(({corners, area}, t) => { if (!area) return; const [low, high] = [Math.min, Math.max].map(pick => [0, 1, 2].map(k => Math.floor(pick(...corners.map(point => corner(point, k))) / CELL))); for (let x = low[0]; x <= high[0]; x++) for (let y = low[1]; y <= high[1]; y++) for (let z = low[2]; z <= high[2]; z++) { const name = `${x},${y},${z}`; if (cells.has(name)) cells.get(name).push(t); else cells.set(name, [t]); } });
  list.forEach((piece, own) => { if (piece.skin || piece.area > .02) return; const step = Math.max(1, Math.floor(piece.triangles.length / 12)), votes = new Map(); let tries = 0;
    for (let i = 0; i < piece.triangles.length; i += step) { tries++; const p = [0, 1, 2].map(k => triangles[piece.triangles[i]].corners.reduce((sum, point) => sum + corner(point, k), 0) / 3), at = p.map(v => Math.floor(v / CELL)), seen = new Set(); let best = -1, least = NEAR;
      for (let x = -1; x < 2; x++) for (let y = -1; y < 2; y++) for (let z = -1; z < 2; z++) for (const t of cells.get(`${at[0] + x},${at[1] + y},${at[2] + z}`) ?? []) { if (seen.has(t)) continue; seen.add(t); const other = of[t]; if (other === own || list[other].area < piece.area * 3 || list[other].skin) continue; const d = distance(p, triangles[t].corners.map(point => [0, 1, 2].map(k => corner(point, k)))); if (d < least) { least = d; best = other; } }
      if (best >= 0) votes.set(best, (votes.get(best) ?? 0) + 1); }
    const [winner, count] = [...votes].sort((a, b) => b[1] - a[1])[0] ?? [-1, 0]; if (count > tries / 2) piece.on = winner; });
}
/** From a point to a triangle. */
function distance(p, [a, b, c]) {
  const sub = (u, v) => [u[0] - v[0], u[1] - v[1], u[2] - v[2]], dot = (u, v) => u[0] * v[0] + u[1] * v[1] + u[2] * v[2], ab = sub(b, a), ac = sub(c, a), ap = sub(p, a), n = [ab[1] * ac[2] - ab[2] * ac[1], ab[2] * ac[0] - ab[0] * ac[2], ab[0] * ac[1] - ab[1] * ac[0]], size = dot(n, n);
  if (size > 1e-18) { const x = [ap[1] * ac[2] - ap[2] * ac[1], ap[2] * ac[0] - ap[0] * ac[2], ap[0] * ac[1] - ap[1] * ac[0]], y = [ab[1] * ap[2] - ab[2] * ap[1], ab[2] * ap[0] - ab[0] * ap[2], ab[0] * ap[1] - ab[1] * ap[0]], u = dot(x, n) / size, v = dot(y, n) / size; if (u >= 0 && v >= 0 && u + v <= 1) return Math.abs(dot(ap, n)) / Math.sqrt(size); }
  const edge = (u, v) => { const d = sub(v, u), t = Math.max(0, Math.min(1, dot(sub(p, u), d) / (dot(d, d) || 1))); return Math.hypot(...[0, 1, 2].map(k => u[k] + d[k] * t - p[k])); }; return Math.min(edge(a, b), edge(b, c), edge(c, a));
}

/** The pieces that go together with one: itself and all that sits on it. Places in the list. */
export function together({list}, place) { const out = new Set([place]); for (let more = true; more;) { more = false; list.forEach((piece, i) => { if (!out.has(i) && out.has(piece.on)) { out.add(i); more = true; } }); } return [...out]; }

/** Whether the trunk stays dressed without the pieces of ``gone`` (places in the list). It is looked at from all sides, from the armpits to the upper thighs:
 *  below a piece that goes there must be other cloth, and what comes to light must show on the finished outfit as well. Mostly nothing is modelled there, and the outfit would have a hole. */
export function dressed(model, mesh, gone) {
  const {list, of, triangles, points} = piecesOf(model, mesh), world = model.world(), height = name => { const bone = model.byName.get(name); return bone && world.get(bone.id)[13]; }, arm = height("LeftArm"), leg = height("LeftUpLeg"); if (arm === undefined || leg === undefined) return true;
  const low = leg - .14, rows = Math.max(1, Math.round((arm - .05 - low) / ROW)), hips = world.get(model.byName.get("Hips")?.id) ?? [], cx = hips[12] ?? 0, cz = hips[14] ?? 0;
  const layers = mesh.around ??= (() => { const cells = Array.from({length: TURNS * rows}, () => []);
    triangles.forEach(({corners, area, texel}, t) => { if (!area) return; const p = corners.map(point => [points[point * 3] - cx, (points[point * 3 + 1] - low) / ROW, points[point * 3 + 2] - cz]); if (p.every(q => q[1] < 0) || p.every(q => q[1] > rows) || p.some(q => Math.abs(q[0]) > .3)) return;
      const e = [0, 1, 2].map(k => (p[1][k] - p[0][k]) * (k === 1 ? ROW : 1)), f = [0, 1, 2].map(k => (p[2][k] - p[0][k]) * (k === 1 ? ROW : 1)), n = [e[1] * f[2] - e[2] * f[1], 0, e[0] * f[1] - e[1] * f[0]], mid = [0, 2].map(k => (p[0][k] + p[1][k] + p[2][k]) / 3); if (n[0] * mid[0] + n[2] * mid[1] <= 0) return; // It faces inwards.
      const q = p.map(([x, y, z]) => [Math.atan2(x, z) / Math.PI / 2 * TURNS, y, Math.hypot(x, z)]); for (const row of q.slice(1)) row[0] += Math.round((q[0][0] - row[0]) / TURNS) * TURNS; const d = (q[1][0] - q[0][0]) * (q[2][1] - q[0][1]) - (q[2][0] - q[0][0]) * (q[1][1] - q[0][1]); if (Math.abs(d) < 1e-9) return;
      for (let y = Math.max(0, Math.ceil(Math.min(...q.map(r => r[1])))); y < Math.min(rows, Math.max(...q.map(r => r[1]))); y++) for (let x = Math.ceil(Math.min(...q.map(r => r[0]))); x < Math.max(...q.map(r => r[0])); x++) { const u = ((x - q[0][0]) * (q[2][1] - q[0][1]) - (q[2][0] - q[0][0]) * (y - q[0][1])) / d, v = ((q[1][0] - q[0][0]) * (y - q[0][1]) - (x - q[0][0]) * (q[1][1] - q[0][1])) / d; if (u < 0 || v < 0 || u + v > 1) continue; cells[y * TURNS + (x % TURNS + TURNS) % TURNS].push([q[0][2] + u * (q[1][2] - q[0][2]) + v * (q[2][2] - q[0][2]), of[t], isSkin(...texel)]); } });
    for (const cell of cells) cell.sort((a, b) => b[0] - a[0]); return cells; })();
  const shown = new Map(), there = new Map(); for (const cell of layers) { if (cell[0]) shown.set(cell[0][1], (shown.get(cell[0][1]) ?? 0) + 1); for (const piece of new Set(cell.map(row => row[1]))) there.set(piece, (there.get(piece) ?? 0) + 1); }
  let bare = 0; const away = new Set(gone); for (const cell of layers) { const top = cell.find(row => !away.has(row[1])), under = i => cell.slice(i + 1).some(row => !away.has(row[1]) && !row[2]);
    if (cell.some((row, i) => away.has(row[1]) && !row[2] && !under(i)) || cell[0] && away.has(cell[0][1]) && !cell[0][2] && (shown.get(top[1]) ?? 0) < Math.max(4, there.get(top[1]) * .1)) bare++; }
  return bare <= SPOTS;
}

/** Leaves out the pieces with these ids: their triangles lose their size, everything else in the file stays where it is. Returns the ids that exist. */
export function leaveOut(model, mesh, ids) {
  const {list, of} = piecesOf(model, mesh); mesh.whole ??= mesh.parts; const away = new Set(list.flatMap((piece, i) => ids.includes(piece.id) ? [i] : [])); let t = 0;
  mesh.parts = mesh.whole.map(part => { const out = part.slice(); for (let i = 0; i < part.length; i += 3, t++) if (away.has(of[t])) out[i + 1] = out[i + 2] = out[i]; return out; }); return [...away].map(i => list[i].id);
}

const PLACES = [[/Head|Neck/, "neck"], [/Hand|Thumb|Index|Middle|Ring|Pinky/, "hand"], [/ForeArm|Arm|Shoulder/, "arm"], [/Foot|Toe/, "foot"], [/Leg|Knee/, "leg"], [/Hips|Pelvis/, "waist"], [/Spine|Chest/, "chest"]];
/** What to call a piece: a moving part (see PARTS of the page) or a place on the body. */
export const nameOf = ({bone}) => { const kind = /_S$|_H$/.test(bone) ? swingKind(bone) : "other"; return kind !== "other" ? kind : PLACES.find(([test]) => test.test(bone))?.[1] ?? "other"; };
