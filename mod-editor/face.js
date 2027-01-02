// SPDX-License-Identifier: AGPL-3.0-or-later
// The face: expressions and glances for the 3D view, and a blush that stays.
//
// The game makes every expression from shapes of the face file, which have the same names for all characters. Its blush is two small pictures that
// lie before the cheeks while an expression shows them. Here the same pictures are put into the picture of the skin.

/** Expressions by the shapes they are made of, in full strength. The first one leaves the face to the motion. */
export const MOODS = {
  motion: null, calm: ["mouth_001"], smile: ["mouth_002"], laugh: ["brow_001", "eye_002", "mouth_004"], wink: ["eye_011", "mouth_002"], closed: ["eye_001"], surprised: ["brow_001", "eye_008", "iris_001", "mouth_008"],
  angry: ["brow_003", "eye_010", "mouth_006"], sad: ["brow_004", "eye_009", "mouth_005"], shy: ["brow_004", "mouth_014", "parts_001", "parts_003"], eager: ["brow_001", "iris_006", "mouth_003"],
};
/** Where the eyes look: [up, to the viewer's right], each from -1 to 1. The first one leaves it to the motion. */
export const GLANCES = {motion: null, ahead: [0, 0], left: [0, -.45], right: [0, .45], up: [.45, 0], down: [-.5, 0]};
const EYES = [[57, 58, 1], [59, 60, -1]]; // The numbers of up and out for each eye in a pose, and where its outside is.

/** The shapes of an expression as the face file counts them: hash of a name to percent. */
export function shapesOf(face, names) { const out = new Map(), wanted = new Set(names); for (const mesh of face.meshes) for (const {name, nameHash} of mesh.shapes.channels) if (wanted.has(name.replace(/^.*\./, ""))) out.set(nameHash, 100); return out; }
/** Turns the eyes in a pose: the 42 numbers of the body, hands and feet, then the muscles. */
export function glance(muscles, [up, right]) { for (const [rise, out, side] of EYES) { muscles[rise] = up; muscles[out] = right * side; } }

/** The blushes of the game, by the shape that spreads them. */
export const BLUSHES = {cheeks: "parts_002", wide: "parts_003", all: "parts_004"};
const FRONT = .15, CELL = 1e-3, BEHIND = 6e-3; // How far a place of the skin may look aside and still take the blush; metres of the map of what is in front, and how far behind that a place may lie.
/** Whether a place of the skin is the one that is seen from the front. */
function frontOf(meshes, skin, low, high) {
  const rows = Math.ceil((high - low) / CELL) + 2, half = 200, wide = half * 2, far = new Float32Array(rows * wide).fill(-Infinity), cell = (x, y) => [Math.round(x / CELL) + half, Math.round((y - low) / CELL)];
  for (const {positions: p, materials, parts} of meshes) parts.forEach((corners, n) => { if (materials[n] !== skin) return; for (let i = 0; i < corners.length; i += 3) { const [a, b, c] = [0, 1, 2].map(k => corners[i + k] * 3), size = (p[b] - p[a]) * (p[c + 1] - p[a + 1]) - (p[c] - p[a]) * (p[b + 1] - p[a + 1]); if (!(size > 1e-12)) continue; const xs = [p[a], p[b], p[c]], ys = [p[a + 1], p[b + 1], p[c + 1]], [x0, y0] = cell(Math.min(...xs), Math.min(...ys)), [x1, y1] = cell(Math.max(...xs), Math.max(...ys));
    for (let y = Math.max(0, y0); y <= Math.min(rows - 1, y1); y++) for (let x = Math.max(0, x0); x <= Math.min(wide - 1, x1); x++) { const px = (x - half) * CELL, py = low + y * CELL, u = ((px - p[a]) * (p[c + 1] - p[a + 1]) - (p[c] - p[a]) * (py - p[a + 1])) / size, v = ((p[b] - p[a]) * (py - p[a + 1]) - (px - p[a]) * (p[b + 1] - p[a + 1])) / size; if (u < 0 || v < 0 || u + v > 1) continue; const z = p[a + 2] * (1 - u - v) + p[b + 2] * u + p[c + 2] * v, at = y * wide + x; if (z > far[at]) far[at] = z; } } });
  return (x, y, z) => { const [i, j] = cell(x, y), front = far[j * wide + i]; return !(i >= 0 && i < wide && j >= 0 && j < rows) || !(front > z + BEHIND); };
}
/** How dense the blush is at a place of its picture, between the texels. */
const sample = ({pixels, width, height}, u, v) => { const x = u * width - .5, y = v * height - .5, x0 = Math.floor(x), y0 = Math.floor(y), a = (cx, cy) => pixels[(Math.max(0, Math.min(height - 1, cy)) * width + Math.max(0, Math.min(width - 1, cx))) * 4 + 3] / 255, p = x - x0, q = y - y0;
  return (a(x0, y0) * (1 - p) + a(x0 + 1, y0) * p) * (1 - q) + (a(x0, y0 + 1) * (1 - p) + a(x0 + 1, y0 + 1) * p) * q; };
/** Its colour there. The shader of these parts draws the lit side twice as bright as the picture. */
const plain = ({pixels, width, height}, u, v, twice) => { const at = (Math.max(0, Math.min(height - 1, Math.floor(v * height))) * width + Math.max(0, Math.min(width - 1, Math.floor(u * width)))) * 4; return [0, 1, 2].map(k => Math.min(255, pixels[at + k] * twice)); };
// The game mixes light, not the numbers of the pictures.
const toLight = Float64Array.from({length: 256}, (_, i) => i / 255 <= .04045 ? i / 255 / 12.92 : ((i / 255 + .055) / 1.055) ** 2.4), toPaint = light => 255 * (light <= .0031308 ? light * 12.92 : 1.055 * light ** (1 / 2.4) - .055);

/** The pictures of the skin with a blush: [{texture, before, after}]. ``blush``: {kind, by: 0 to 1 and above, color: [r, g, b] or nothing for the game's own};
 *  ``read(texture)`` gives the pixels of a texture as they are now, from the bottom. */
export function blushed(model, {kind = "cheeks", by = 0, color}, read) {
  const parts = model.meshes.find(mesh => mesh.materials.some(material => material.name === "m_rge")), skin = model.materials.find(material => material.name === "m_fce"); if (!(by > 0) || !parts || !skin?.slots._BaseMap?.block) return [];
  const own = parts.materials.findIndex(material => material.name === "m_rge"), {slots} = parts.materials[own]; if (!slots._BaseMap?.block) return [];
  const dense = {pixels: read(slots._BaseMap), width: slots._BaseMap.width, height: slots._BaseMap.height}, dark = slots._ShadeMap?.block ? {pixels: read(slots._ShadeMap), width: slots._ShadeMap.width, height: slots._ShadeMap.height} : dense;
  const spread = model.mold(parts, shapesOf(model, ["parts_001", BLUSHES[kind] ?? BLUSHES.cheeks])), list = parts.parts[own], patches = [], sheets = Array.from({length: parts.count}, (_, i) => i), sheet = i => sheets[i] === i ? i : sheets[i] = sheet(sheets[i]);
  for (let i = 0; i < list.length; i += 3) for (const k of [1, 2]) sheets[sheet(list[i + k])] = sheet(list[i]);
  for (let i = 0; i < list.length; i += 3) { const c = [...list.subarray(i, i + 3)], [a, b, d] = c.map(v => [spread[v * 3], spread[v * 3 + 1]]), size = (b[0] - a[0]) * (d[1] - a[1]) - (d[0] - a[0]) * (b[1] - a[1]); if (Math.abs(size) > 1e-10) patches.push({a, b, d, size, sheet: sheet(c[0]), uv: c.map(v => [parts.uv[v * 2], parts.uv[v * 2 + 1]])}); }
  if (!patches.length) return []; const low = Math.min(...patches.flatMap(({a, b, d}) => [a[1], b[1], d[1]])), high = Math.max(...patches.flatMap(({a, b, d}) => [a[1], b[1], d[1]]));
  /** What the blush is at a place seen from the front: its places in the picture. Two sheets may lie over each other. */
  const under = (x, y) => { const found = []; let last; for (const {a, b, d, size, sheet, uv} of patches) { if (sheet === last) continue; const u = ((x - a[0]) * (d[1] - a[1]) - (d[0] - a[0]) * (y - a[1])) / size, v = ((b[0] - a[0]) * (y - a[1]) - (x - a[0]) * (b[1] - a[1])) / size; if (u >= 0 && v >= 0 && u + v <= 1) { last = sheet; found.push([0, 1].map(k => uv[0][k] * (1 - u - v) + uv[1][k] * u + uv[2][k] * v)); } } return found; };
  const skinned = model.meshes.filter(mesh => mesh.materials.includes(skin)), inFront = frontOf(skinned, skin, low, high); // The skin is made of several meshes, and the inside of the mouth has the same picture.
  return [["_BaseMap", dense, 2], ["_ShadeMap", dark, dark === dense ? 2 : 1]].flatMap(([slot, tint, twice]) => { const texture = skin.slots[slot]; if (!texture?.block) return []; const {width, height} = texture, before = read(texture), after = before.slice(), done = new Uint8Array(width * height);
    for (const mesh of skinned) mesh.parts.forEach((corners, n) => { if (mesh.materials[n] !== skin) return; const {positions: p, uv} = mesh;
      for (let i = 0; i < corners.length; i += 3) { const [a, b, c] = corners.subarray(i, i + 3), e = [0, 1, 2].map(k => p[b * 3 + k] - p[a * 3 + k]), f = [0, 1, 2].map(k => p[c * 3 + k] - p[a * 3 + k]), way = [e[1] * f[2] - e[2] * f[1], e[2] * f[0] - e[0] * f[2], e[0] * f[1] - e[1] * f[0]], long = Math.hypot(...way); if (!(way[2] > FRONT * long)) continue;
        const ys = [a, b, c].map(v => p[v * 3 + 1]); if (Math.max(...ys) < low || Math.min(...ys) > high) continue; const s = [a, b, c].map(v => [uv[v * 2] * width - .5, uv[v * 2 + 1] * height - .5]), size = (s[1][0] - s[0][0]) * (s[2][1] - s[0][1]) - (s[2][0] - s[0][0]) * (s[1][1] - s[0][1]); if (Math.abs(size) < 1e-9) continue;
        for (let y = Math.max(0, Math.ceil(Math.min(...s.map(q => q[1])) - .5)); y <= Math.min(height - 1, Math.max(...s.map(q => q[1])) + .5); y++) for (let x = Math.max(0, Math.ceil(Math.min(...s.map(q => q[0])) - .5)); x <= Math.min(width - 1, Math.max(...s.map(q => q[0])) + .5); x++) { if (done[y * width + x]) continue;
          const u = ((x - s[0][0]) * (s[2][1] - s[0][1]) - (s[2][0] - s[0][0]) * (y - s[0][1])) / size, v = ((s[1][0] - s[0][0]) * (y - s[0][1]) - (x - s[0][0]) * (s[1][1] - s[0][1])) / size; if (u < -.02 || v < -.02 || u + v > 1.02) continue; done[y * width + x] = 1;
          const at = (y * width + x) * 4, [px, py, pz] = [0, 1, 2].map(k => p[a * 3 + k] + e[k] * u + f[k] * v); if (!inFront(px, py, pz)) continue; for (const [s, t] of under(px, py)) { const share = Math.min(1, sample(dense, s, t) * by); if (share <= 0) continue; const ink = color ?? plain(tint, s, t, twice); for (let k = 0; k < 3; k++) after[at + k] = toPaint(toLight[after[at + k]] * (1 - share) + toLight[ink[k]] * share); } } } });
    return [{texture, before, after}]; });
}
