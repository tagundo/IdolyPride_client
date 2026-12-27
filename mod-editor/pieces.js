// SPDX-License-Identifier: AGPL-3.0-or-later
// The pieces of an outfit. A piece is what touches and shares one outline colour:
// the artists gave each part of the cloth its own, so a jacket, a belt or a ribbon comes apart even where the points are joined.
import {isSkin, outlines} from "./model.js";

const CELL = .03, NEAR = .008; // Metres: the grid of the search, and how close a button lies to its cloth.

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

/** The triangles of the pieces with these ids. */
export function leaveOutOf(model, mesh, ids) { const {list, of} = piecesOf(model, mesh), out = []; for (let t = 0; t < of.length; t++) if (of[t] >= 0 && ids.includes(list[of[t]].id)) out.push(t); return out; }
