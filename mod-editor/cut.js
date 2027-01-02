// SPDX-License-Identifier: AGPL-3.0-or-later
// Choosing triangles of an outfit and taking them away. A set is a Uint8Array with one byte for each triangle of a mesh, in the order of its parts.
import {leaveOutOf, piecesOf, together} from "./pieces.js";

const SPOT = 1e-5, CELL = .01; // Metres: points this near are one; the grid of the search for the other side.

// ---- As text, for the recipe: one bit for each triangle. ----
export function toText(set) { const raw = new Uint8Array(Math.ceil(set.length / 8)); set.forEach((on, i) => { if (on) raw[i >> 3] |= 1 << (i & 7); }); let text = ""; for (let i = 0; i < raw.length; i += 4096) text += String.fromCharCode(...raw.subarray(i, i + 4096)); return btoa(text); }
export function fromText(text, size) { const out = new Uint8Array(size); let raw; try { raw = atob(text); } catch { return out; } for (let i = 0; i < size && i >> 3 < raw.length; i++) out[i] = raw.charCodeAt(i >> 3) >> (i & 7) & 1; return out; }

export const sizeOf = mesh => (mesh.whole ?? mesh.parts).reduce((sum, part) => sum + part.length / 3, 0);
/** The triangles that a recipe takes away from the mesh with this number. ``hidden`` names pieces, as the first version kept them. */
export function goneIn(recipe, model, number) {
  const mesh = model.meshes[number], size = sizeOf(mesh), set = recipe.cut?.[number] ? fromText(recipe.cut[number], size) : new Uint8Array(size);
  const ids = (recipe.hidden ?? []).map(name => name.split(":").map(Number)).filter(([i]) => i === number).map(([, id]) => id); if (ids.length) leaveOutOf(model, mesh, ids).forEach(t => { set[t] = 1; }); return set;
}
/** Takes triangles away: they lose their size, and everything else in the file stays where it is. Returns how many. */
export function apply(mesh, gone) { mesh.whole ??= mesh.parts; let t = 0, count = 0; mesh.parts = mesh.whole.map(part => { const out = part.slice(); for (let i = 0; i < part.length; i += 3, t++) if (gone[t]) { out[i + 1] = out[i + 2] = out[i]; count++; } return out; }); return count; }

/** The text of a set without the triangles of some parts of the mesh, for a file that no longer has them. */
export function withoutParts(text, mesh, drop) { const set = fromText(text, sizeOf(mesh)), out = []; let t = 0; (mesh.whole ?? mesh.parts).forEach((part, i) => { for (let k = 0; k < part.length; k += 3, t++) if (!drop(i)) out.push(set[t]); }); return out.some(Boolean) ? toText(Uint8Array.from(out)) : null; }

// ---- What belongs together ----
/** Three corners for each triangle, with points at one place under one number, and the middle of each triangle. */
function shapeOf(mesh) {
  if (mesh.form) return mesh.form; const points = mesh.original ?? mesh.positions, whole = mesh.whole ?? mesh.parts, known = new Map(), number = Int32Array.from({length: mesh.count}, (_, i) => { const name = [0, 1, 2].map(k => Math.round(points[i * 3 + k] / SPOT)).join(); if (!known.has(name)) known.set(name, i); return known.get(name); });
  const size = sizeOf(mesh), corners = new Int32Array(size * 3), middle = new Float32Array(size * 3), around = new Map(); let at = 0; for (const part of whole) for (let i = 0; i < part.length; i += 3, at++) for (let k = 0; k < 3; k++) { const point = part[i + k]; corners[at * 3 + k] = number[point]; for (let r = 0; r < 3; r++) middle[at * 3 + r] += points[point * 3 + r] / 3; }
  for (let t = 0; t < size; t++) for (let k = 0; k < 3; k++) { const point = corners[t * 3 + k], list = around.get(point); if (list) list.push(t); else around.set(point, [t]); } return mesh.form = {corners, middle, around, size};
}
/** Everything that hangs together with triangle ``t``, as far as ``open`` lets it. */
export function island(mesh, t, open = () => true) { const {corners, around} = shapeOf(mesh), seen = new Set([t]), rest = [t]; while (rest.length) { const now = rest.pop(); for (let k = 0; k < 3; k++) for (const next of around.get(corners[now * 3 + k])) if (!seen.has(next) && open(next)) { seen.add(next); rest.push(next); } } return [...seen]; }
/** The piece of triangle ``t`` with what sits on it: cloth of one outline colour, see pieces.js. */
export function piece(model, mesh, t) { const pieces = piecesOf(model, mesh), place = pieces.of[t]; if (!(place >= 0)) return [t]; const wanted = new Set(together(pieces, place)), out = []; for (let i = 0; i < pieces.of.length; i++) if (wanted.has(pieces.of[i])) out.push(i); return out; }
/** One ring of triangles more, or one less. */
export function wider(mesh, set, more) { const {corners, around, size} = shapeOf(mesh), out = set.slice(); for (let t = 0; t < size; t++) if (!set[t] === !!more) { for (let k = 0; k < 3; k++) if (around.get(corners[t * 3 + k]).some(next => !!set[next] === !!more)) { out[t] = more ? 1 : 0; break; } } return out; }
/** The same triangles on the other half of the body, where there are any. */
export function mirrored(mesh, list) {
  const {middle, size} = shapeOf(mesh), cells = mesh.sides ??= (() => { const map = new Map(); for (let t = 0; t < size; t++) { const name = [0, 1, 2].map(k => Math.floor(middle[t * 3 + k] / CELL)).join(); if (map.has(name)) map.get(name).push(t); else map.set(name, [t]); } return map; })();
  const out = []; for (const t of list) { const p = [-middle[t * 3], middle[t * 3 + 1], middle[t * 3 + 2]], at = p.map(v => Math.floor(v / CELL)); let best = -1, least = 6e-3; for (let x = -1; x < 2; x++) for (let y = -1; y < 2; y++) for (let z = -1; z < 2; z++) for (const other of cells.get(`${at[0] + x},${at[1] + y},${at[2] + z}`) ?? []) { const d = Math.hypot(middle[other * 3] - p[0], middle[other * 3 + 1] - p[1], middle[other * 3 + 2] - p[2]); if (d < least) { least = d; best = other; } } if (best >= 0) out.push(best); } return out;
}

// ---- What is on the screen ----
/** The picture of one state of the model as numbers: which triangle is in front at each pixel, and how far.
 *  ``rows``: {points: as they stand, index: three corners for each triangle}; ``matrix`` as WebGL takes it. */
export function screenOf(rows, matrix, width, height) {
  const ids = new Int32Array(width * height).fill(-1), depth = new Float32Array(width * height).fill(Infinity), places = [], starts = []; let first = 0;
  for (const {points, index} of rows) { const count = points.length / 3, at = new Float32Array(count * 3); for (let i = 0; i < count; i++) { const x = points[i * 3], y = points[i * 3 + 1], z = points[i * 3 + 2], w = matrix[3] * x + matrix[7] * y + matrix[11] * z + matrix[15]; at[i * 3] = ((matrix[0] * x + matrix[4] * y + matrix[8] * z + matrix[12]) / w + 1) / 2 * width; at[i * 3 + 1] = (1 - (matrix[1] * x + matrix[5] * y + matrix[9] * z + matrix[13]) / w) / 2 * height; at[i * 3 + 2] = w > 0 ? w : NaN; }
    places.push(at); starts.push(first); for (let t = 0; t < index.length / 3; t++) { const a = index[t * 3] * 3, b = index[t * 3 + 1] * 3, c = index[t * 3 + 2] * 3, ax = at[a], ay = at[a + 1], bx = at[b], by = at[b + 1], cx = at[c], cy = at[c + 1], d = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay); if (!(d > 1e-6)) continue; // Only what faces the viewer.
      const x0 = Math.max(0, Math.ceil(Math.min(ax, bx, cx) - .5)), x1 = Math.min(width - 1, Math.floor(Math.max(ax, bx, cx) - .5)), y0 = Math.max(0, Math.ceil(Math.min(ay, by, cy) - .5)), y1 = Math.min(height - 1, Math.floor(Math.max(ay, by, cy) - .5));
      for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) { const px = x + .5 - ax, py = y + .5 - ay, u = (px * (cy - ay) - (cx - ax) * py) / d, v = ((bx - ax) * py - px * (by - ay)) / d; if (u < 0 || v < 0 || u + v > 1) continue; const far = at[a + 2] * (1 - u - v) + at[b + 2] * u + at[c + 2] * v, to = y * width + x; if (far < depth[to]) { depth[to] = far; ids[to] = first + t; } } }
    first += index.length / 3; }
  return {width, height, matrix, ids, depth, rows, places, starts};
}
const NONE = -1;
/** The triangle at a place, or the nearest one within ``reach`` pixels: a finger is wide. {row, t} or null. */
export function under(screen, x, y, reach = 0) { const {width, height, ids} = screen; let best = NONE, least = Infinity; for (let v = Math.max(0, Math.floor(y - reach)); v <= Math.min(height - 1, y + reach); v++) for (let u = Math.max(0, Math.floor(x - reach)); u <= Math.min(width - 1, x + reach); u++) { const id = ids[v * width + u], d = Math.hypot(u + .5 - x, v + .5 - y); if (id >= 0 && d < least && d <= Math.max(1, reach)) { least = d; best = id; } } return best < 0 ? null : placeOf(screen, best); }
const placeOf = ({starts}, id) => { let row = starts.length - 1; while (starts[row] > id) row--; return {row, t: id - starts[row]}; };
/** The triangles of one row inside an area, ``inside(x, y)`` with ``box`` around it: those that can be seen, or with ``through`` all of them. */
export function area(screen, row, [left, top, right, bottom], inside, through) {
  const {width, height, ids, depth, rows, places, starts} = screen, {index} = rows[row], at = places[row], first = starts[row], size = index.length / 3, out = new Set();
  if (!through) for (let y = Math.max(0, Math.floor(top)); y <= Math.min(height - 1, bottom); y++) for (let x = Math.max(0, Math.floor(left)); x <= Math.min(width - 1, right); x++) { const id = ids[y * width + x] - first; if (id >= 0 && id < size && inside(x + .5, y + .5)) out.add(id); }
  for (let t = 0; t < size; t++) { const a = index[t * 3] * 3, b = index[t * 3 + 1] * 3, c = index[t * 3 + 2] * 3; if (a === b && b === c) continue; const x = (at[a] + at[b] + at[c]) / 3, y = (at[a + 1] + at[b + 1] + at[c + 1]) / 3; if (!(x >= left && x <= right && y >= top && y <= bottom) || !inside(x, y)) continue; // Triangles smaller than a pixel count by their middle.
    if (through) out.add(t); else if (x >= 0 && y >= 0 && x < width && y < height && (at[b] - at[a]) * (at[c + 1] - at[a + 1]) - (at[c] - at[a]) * (at[b + 1] - at[a + 1]) > 0 && (at[a + 2] + at[b + 2] + at[c + 2]) / 3 < depth[Math.floor(y) * width + Math.floor(x)] + .004) out.add(t); }
  return [...out];
}

