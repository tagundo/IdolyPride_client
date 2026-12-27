// SPDX-License-Identifier: AGPL-3.0-or-later
// The picture of an outfit in the lists of the game: the cloth alone, like a sticker with a thick dark edge.
import {piecesOf} from "./pieces.js";

export const ICON = 256;
const EDGE = [38, 34, 44], WIDE = 4.5; // Colour and width of the edge, as in the pictures of the game.
const LIMB = /^(Left|Right)(Leg|Foot|Toe|Hand)|Knee/, LEGS = /^(Left|Right)(UpLeg|Leg|Foot|Toe)|Knee/;

/** Shoes, socks, gloves and skin are not part of the pictures: the triangles of ``mesh`` without them. */
export function clothOnly(model, mesh) {
  const {list, of} = piecesOf(model, mesh); if (!list.length) return mesh.parts;
  const wanted = list.map(piece => { if (piece.skin) return false; let limb = 0, legs = 0; for (const [bone, area] of piece.bones) { if (LIMB.test(bone)) limb += area; if (LEGS.test(bone)) legs += area; } return limb < piece.area * .6 && legs < piece.area * .95; }); if (!wanted.some(Boolean)) return mesh.parts;
  list.forEach((piece, i) => { if (piece.on !== null && !wanted[piece.on]) wanted[i] = false; }); let t = 0; return mesh.parts.map(part => { const out = part.slice(); for (let i = 0; i < part.length; i += 3, t++) if (of[t] < 0 || !wanted[of[t]]) out[i + 1] = out[i + 2] = out[i]; return out; });
}

/** Where something is on a picture: [left, top, right, bottom], or null for an empty one. */
export function boxOf(pixels, edge) { let box = null; for (let y = 0; y < edge; y++) for (let x = 0; x < edge; x++) if (pixels[(y * edge + x) * 4 + 3]) box = box ? [Math.min(box[0], x), box[1], Math.max(box[2], x + 1), y + 1] : [x, y, x + 1, y + 1]; return box; }

/** Makes the small picture from a large square one (a whole number of times as wide), both from the top. */
export function sticker(pixels, edge, size = ICON) {
  const by = edge / size, cover = new Float32Array(size * size), sum = new Float32Array(size * size * 3), out = new Uint8ClampedArray(size * size * 4);
  for (let y = 0; y < edge; y++) for (let x = 0; x < edge; x++) { const from = (y * edge + x) * 4, a = pixels[from + 3] / 255 / by / by; if (!a) continue; const to = Math.floor(y / by) * size + Math.floor(x / by); cover[to] += a; for (let k = 0; k < 3; k++) sum[to * 3 + k] += pixels[from + k] * a; }
  const reach = Math.ceil(WIDE), near = []; for (let y = -reach; y <= reach; y++) for (let x = -reach; x <= reach; x++) { const share = Math.min(1, WIDE + .5 - Math.hypot(x, y)); if (share > 0) near.push([x, y, share]); }
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) { const at = y * size + x, own = Math.min(1, cover[at]); let edged = own; if (own < 1) for (const [dx, dy, share] of near) { const u = x + dx, v = y + dy; if (u >= 0 && v >= 0 && u < size && v < size && cover[v * size + u] * share > edged) edged = Math.min(1, cover[v * size + u] * share); }
    if (!edged) { out.set(EDGE, at * 4); continue; } // Clear, but in the colour of the edge: it packs better.
    for (let k = 0; k < 3; k++) out[at * 4 + k] = (sum[at * 3 + k] + EDGE[k] * (edged - own)) / edged; out[at * 4 + 3] = edged * 255; }
  return out;
}
