// SPDX-License-Identifier: AGPL-3.0-or-later
// More room in the cloth of an outfit at the places where something came out through it in a dance. pierce.js finds out how much; the body stays.
import {piecesOf} from "./pieces.js";

const ROUND = .01; // Metres: how wide a place is moved as a whole.
const smooth = v => { v = Math.min(1, Math.max(0, v)); return v * v * (3 - 2 * v); };

/** Gives the cloth the room of ``room``: rows of {mesh, pieces: the ids of the pieces that move, at: [point, tenths of a millimetre, ...]}; less than 0 for a lining, whose outside is the inside. Before the light is made anew. */
export function widen(model, room) {
  for (const {mesh: number, pieces: ids, at} of room ?? []) { const mesh = model.meshes[number]; if (!mesh || !(at?.length > 1)) continue; const {list, of, triangles} = piecesOf(model, mesh), {positions} = mesh, moving = new Set(ids), member = new Set(), others = new Set(), ways = new Map(), name = point => `${Math.round(positions[point * 3] / 1e-5)},${Math.round(positions[point * 3 + 1] / 1e-5)},${Math.round(positions[point * 3 + 2] / 1e-5)}`;
    triangles.forEach(({corners}, t) => { const piece = list[of[t]]; if (!piece) return; if (piece.skin || !moving.has(piece.id)) { for (const point of corners) others.add(name(point)); return; } const [a, b, c] = corners.map(point => point * 3), e = [0, 1, 2].map(r => positions[b + r] - positions[a + r]), f = [0, 1, 2].map(r => positions[c + r] - positions[a + r]), n = [e[1] * f[2] - e[2] * f[1], e[2] * f[0] - e[0] * f[2], e[0] * f[1] - e[1] * f[0]];
      for (const point of corners) { member.add(point); const key = name(point), sum = ways.get(key); if (sum) n.forEach((v, r) => { sum[r] += v; }); else ways.set(key, [...n]); } });
    const wayOf = point => { const sum = ways.get(name(point)), long = sum && Math.hypot(...sum); return long > 1e-14 ? sum.map(v => v / long) : null; }, asks = []; for (let i = 0; i + 1 < at.length; i += 2) { const point = at[i], by = Math.abs(at[i + 1]) / 1e4, way = point < mesh.count && member.has(point) && wayOf(point)?.map(v => v * Math.sign(at[i + 1])); if (way && by > 0) asks.push({x: positions[point * 3], y: positions[point * 3 + 1], z: positions[point * 3 + 2], by, way, far: ROUND + .02 + by * 3}); } if (!asks.length) continue;
    const held = [...others].filter(key => ways.has(key)).map(key => key.split(",").map(v => v * 1e-5)).filter(([x, y, z]) => asks.some(ask => Math.hypot(ask.x - x, ask.y - y, ask.z - z) < ask.far + .02)), moved = new Map();
    for (const point of member) { const key = name(point); if (moved.has(key)) continue; const x = positions[point * 3], y = positions[point * 3 + 1], z = positions[point * 3 + 2], own = wayOf(point); let most = 0, sum = [0, 0, 0];
      for (const ask of asks) { const d = Math.hypot(ask.x - x, ask.y - y, ask.z - z); if (d >= ask.far) continue; const share = smooth(1 - (d - ROUND) / (ask.far - ROUND)) * (own ? smooth(Math.abs(own[0] * ask.way[0] + own[1] * ask.way[1] + own[2] * ask.way[2]) * 2) : 1), by = ask.by * share; if (by > most) most = by; for (let r = 0; r < 3; r++) sum[r] += ask.way[r] * by; }
      const long = Math.hypot(...sum); if (!(most > 5e-5) || !(long > 1e-12)) { moved.set(key, null); continue; } let near = .02; for (const [p, q, r] of held) { const d = Math.hypot(p - x, q - y, r - z); if (d < near) near = d; } const by = most * smooth(near / .02); moved.set(key, sum.map(v => v / long * by)); } // Where the cloth is one with the skin or with a cloth that stays, it stays too.
    const to = [...member].map(point => [point, moved.get(name(point))]); for (const [point, by] of to) if (by) for (let r = 0; r < 3; r++) positions[point * 3 + r] += by[r]; }
}
