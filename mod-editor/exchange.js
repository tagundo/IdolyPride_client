// SPDX-License-Identifier: AGPL-3.0-or-later
// What the GLB and the FBX file of an outfit have in common: the outfit in the directions of 3D programs, and back.
//
// A file from a 3D program has other points in another order. So the mesh is written anew, and what such a file does not
// know (the colours that steer the game's shaders, the direction of the outline) comes from the nearest original point.
import {standing} from "./body.js";
import {multiply} from "./model.js";

export const fail = (code, detail = "") => { throw Object.assign(new Error(code), {detail}); };
export const MOST = 65000; // Points of one mesh; an outfit of the game has about 10,000.
export const plainName = name => String(name ?? "").replace(/\.\d{3}$/, ""); // Blender numbers copies: "m_bdy.001".
export const turnBack = m => { // The inverse of a matrix of 16 numbers without perspective.
  const [a, b, c, , d, e, f, , g, h, k, , x, y, z] = m, size = a * (e * k - f * h) - d * (b * k - c * h) + g * (b * f - c * e); if (Math.abs(size) < 1e-12) fail("file_invalid");
  const r = [(e * k - f * h) / size, (h * c - b * k) / size, (b * f - e * c) / size, (g * f - d * k) / size, (a * k - g * c) / size, (d * c - a * f) / size, (d * h - g * e) / size, (g * b - a * h) / size, (a * e - d * b) / size];
  return [r[0], r[1], r[2], 0, r[3], r[4], r[5], 0, r[6], r[7], r[8], 0, -(r[0] * x + r[3] * y + r[6] * z), -(r[1] * x + r[4] * y + r[7] * z), -(r[2] * x + r[5] * y + r[8] * z), 1]; };
const mirrored = m => m.map((v, i) => (i % 4 === 0) !== (i < 4) ? -v : v); // Unity counts x to the other side.


const whole = part => part.filter((_, i) => { const at = i - i % 3; return part[at] !== part[at + 1] || part[at + 1] !== part[at + 2]; });
/** A mesh without the points that belong to no triangle, such as those of a piece that was left out. */
function withoutLoose(row) {
  const number = new Int32Array(row.count).fill(-1); let count = 0; for (const {indices} of row.primitives) for (const i of indices) if (number[i] < 0) number[i] = 0; number.forEach((v, i) => { if (!v) number[i] = count++; });
  const keep = (list, width) => { const out = new list.constructor(count * width); number.forEach((to, i) => { if (to >= 0) out.set(list.subarray(i * width, (i + 1) * width), to * width); }); return out; };
  return {...row, count, position: keep(row.position, 3), normal: keep(row.normal, 3), uv: keep(row.uv, 2), joint: keep(row.joint, 4), weight: keep(row.weight, 4), primitives: row.primitives.map(({material, indices}) => ({material, indices: indices.map(i => number[i])}))};
}
/** The outfit as it stands, with its edits: y up, looking along z, x to its left. Bones without use for a 3D program stay out. */
export function sceneOf(name, model) {
  const world = model.world(), at = new Map(), bones = [], drawn = new Set(model.meshes.map(mesh => mesh.renderer.m_GameObject.m_PathID)), used = new Map(), materials = [];
  const place = bone => { if (at.has(bone.id)) return at.get(bone.id); const above = model.bones.get(bone.parent); if (!above) { at.set(bone.id, -1); return -1; } const parent = place(above); if (parent === null || drawn.has(bone.node.m_GameObject.m_PathID) || Math.min(bone.s.x, bone.s.y, bone.s.z) < 1e-6) { at.set(bone.id, null); return null; }
    const index = bones.push({name: bone.name, parent, translation: [-bone.p.x, bone.p.y, bone.p.z], rotation: [bone.q.x, -bone.q.y, -bone.q.z, bone.q.w], scale: [bone.s.x, bone.s.y, bone.s.z], world: mirrored(world.get(bone.id))}) - 1; at.set(bone.id, index); return index; };
  for (const bone of model.bones.values()) place(bone);
  const materialOf = material => { if (!used.has(material)) used.set(material, materials.push({name: material.name, cut: /co$|alp/.test(material.name), picture: material.slots._BaseMap?.name ?? null}) - 1); return used.get(material); };
  const meshes = model.meshes.map(mesh => { const {points, turns} = standing(model, mesh), {count} = mesh, position = new Float32Array(count * 3), normal = new Float32Array(count * 3), uv = new Float32Array(count * 2), joint = new Uint16Array(count * 4), weight = new Float32Array(count * 4);
    for (let i = 0; i < count; i++) { const n = [0, 1, 2].map(r => turns[i * 9 + r] * mesh.normals[i * 3] + turns[i * 9 + 3 + r] * mesh.normals[i * 3 + 1] + turns[i * 9 + 6 + r] * mesh.normals[i * 3 + 2]), length = Math.hypot(...n) || 1;
      for (let r = 0; r < 3; r++) { const sign = r ? 1 : -1; position[i * 3 + r] = sign * points[i * 3 + r]; normal[i * 3 + r] = sign * n[r] / length; } uv[i * 2] = mesh.uv[i * 2]; uv[i * 2 + 1] = mesh.uv[i * 2 + 1];
      let sum = 0; for (let k = 0; k < 4; k++) sum += mesh.weights[i * 4 + k]; for (let k = 0; k < 4; k++) { const w = mesh.weights[i * 4 + k] / (sum || 1); if (w) { weight[i * 4 + k] = w; joint[i * 4 + k] = Math.max(0, at.get(mesh.bones[mesh.joints[i * 4 + k]]) ?? 0); } } }
    const parts = mesh.parts.map(part => whole(part)), row = {name: mesh.name, count, position, normal, uv, joint, weight, primitives: parts.map((part, i) => ({material: materialOf(mesh.materials[i]), indices: turnedRound(part)})).filter(row => row.indices.length)}; return parts.some((part, i) => part.length < mesh.parts[i].length) ? withoutLoose(row) : row; });
  return {name: name.replace(/_(body|hair|face)$/, ""), file: name, bones, meshes, materials};
}
/** The other side of every triangle: a mirrored model needs it. */
export function turnedRound(indices) { for (let k = 0; k < indices.length; k += 3) [indices[k + 1], indices[k + 2]] = [indices[k + 2], indices[k + 1]]; return indices; }

/** Parts from a file, in the directions of ``sceneOf``, as Unity counts: {name, material, points, normals (or null), uv, joints, weights, triangles}. */
export function toUnity(parts) {
  const real = parts.filter(part => !(part.name === "Icosphere" && !part.material && part.triangles.length === 240 && !part.joints.some(row => row.length))); if (!real.length) fail("file_without_mesh"); // Blender's picture of a bone.
  return real.map(part => { const points = part.points.map((v, i) => i % 3 ? v : -v), triangles = turnedRound(part.triangles.slice()), normals = part.normals ? part.normals.map((v, i) => i % 3 ? v : -v) : shadeNormals(points, triangles); return {...part, points, normals, triangles}; });
}
function shadeNormals(points, triangles) { const normals = new Float32Array(points.length); for (let k = 0; k < triangles.length; k += 3) { const [a, b, c] = [triangles[k] * 3, triangles[k + 1] * 3, triangles[k + 2] * 3], p = [0, 1, 2].map(r => points[b + r] - points[a + r]), q = [0, 1, 2].map(r => points[c + r] - points[a + r]), n = [p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]]; for (const at of [a, b, c]) for (let r = 0; r < 3; r++) normals[at + r] += n[r]; } return normals; }

const LAYOUT = {0: [0, 0, 0, 3], 1: [0, 12, 0, 3], 2: [0, 24, 0, 4], 3: [1, 0, 2, 4], 4: [1, 4, 1, 2], 12: [2, 0, 0, 4], 13: [2, 16, 10, 4]}, STRIDES = [40, 8, 32]; // The order of the game's own outfits: channel to stream, offset, format, width.
export const halfOf = value => { const sign = value < 0 || Object.is(value, -0) ? 0x8000 : 0, v = Math.abs(value); if (v >= 65520) return sign | 0x7c00; if (v < 2 ** -14) return sign | Math.round(v * 2 ** 24); let e = Math.floor(Math.log2(v)), m = Math.round((v / 2 ** e - 1) * 1024); if (m === 1024) { m = 0; e++; } return sign | e + 15 << 10 | m; };
export const crc32 = text => { let c = ~0; for (const byte of new TextEncoder().encode(text)) { c ^= byte; for (let k = 0; k < 8; k++) c = c >>> 1 ^ (c & 1 ? 0xedb88320 : 0); } return ~c >>> 0; };
const key = (x, y, z) => `${Math.round(x * 5e3)},${Math.round(y * 5e3)},${Math.round(z * 5e3)}`;

/** Puts the parts of a GLB file in place of the meshes of ``model``. The model must be opened again afterwards.
 *  Returns what had to be guessed: names of bones and materials that the outfit does not have. */
export function putMeshes(model, parts) {
  const unknown = {bones: new Set(), materials: new Set()}, wanted = new Map(model.meshes.map(mesh => [mesh, mesh.materials.map(() => [])]));
  for (const part of parts) { const rows = model.meshes.flatMap(mesh => mesh.materials.map((material, slot) => ({mesh, slot, material}))), best = rows.find(row => row.material.name === part.material && row.mesh.name === part.name) ?? rows.find(row => row.material.name === part.material) ?? rows.find(row => row.mesh.name === part.name) ?? rows[0]; if (best.material.name !== part.material) unknown.materials.add(part.material || "?"); wanted.get(best.mesh)[best.slot].push(part); }
  if ([...wanted.values()].every(slots => slots.every(list => !list.length))) fail("file_without_mesh");
  for (const [mesh, slots] of wanted) { const count = slots.flat().reduce((sum, part) => sum + part.points.length / 3, 0); if (count > MOST) fail("file_too_many_points", String(count)); writeMesh(model, mesh, slots, count, unknown); }
  return {bones: [...unknown.bones], materials: [...unknown.materials]};
}

/** For each point: the direction its triangles face where its own normal is turned more than 75 degrees from it, otherwise null.
 *  Blender turns single corners like that when points next to a sliver are moved; they show as a dark patch. */
function twisted(points, normals, lists) {
  const sum = new Float32Array(points.length); for (const list of lists) for (let i = 0; i < list.length; i += 3) { const [a, b, c] = [list[i] * 3, list[i + 1] * 3, list[i + 2] * 3], e = [0, 1, 2].map(k => points[b + k] - points[a + k]), f = [0, 1, 2].map(k => points[c + k] - points[a + k]), face = [e[1] * f[2] - e[2] * f[1], e[2] * f[0] - e[0] * f[2], e[0] * f[1] - e[1] * f[0]]; for (const at of [a, b, c]) for (let k = 0; k < 3; k++) sum[at + k] += face[k]; }
  return i => { const face = [...sum.subarray(i * 3, i * 3 + 3)], n = normals.subarray(i * 3, i * 3 + 3), long = Math.hypot(...face), size = Math.hypot(...n); return long > 1e-12 && face[0] * n[0] + face[1] * n[1] + face[2] * n[2] < .26 * long * size ? face.map(v => v / long) : null; };
}
function writeMesh(model, mesh, slots, count, unknown) {
  const {assets} = model, object = assets.byId.get(mesh.renderer.m_Mesh.m_PathID), value = assets.read(object), world = model.world(), old = standing(model, mesh), number = new Map(mesh.bones.map((id, i) => [model.bones.get(id)?.name, i])), all = mesh.bind.map((bind, i) => multiply(world.get(mesh.bones[i]), bind));
  const boneOf = name => { if (number.has(name)) return number.get(name); if (!model.byName.has(name)) unknown.bones.add(name); for (let up = model.byName.get(name); up; up = model.bones.get(up.parent)) if (number.has(up.name)) return number.get(up.name); return 0; };
  // The nearest original point, with a preference for one that faces the same way at the same place of the picture.
  const cells = new Map(), SIZE = .02, cell = (x, y, z) => `${x},${y},${z}`; for (let i = 0; i < mesh.count; i++) { const name = cell(...[0, 1, 2].map(r => Math.floor(old.points[i * 3 + r] / SIZE))); if (cells.has(name)) cells.get(name).push(i); else cells.set(name, [i]); }
  const nearest = (p, n, u, v) => { let best = -1, least = Infinity; const at = p.map(c => Math.floor(c / SIZE)), look = i => { const d = (old.points[i * 3] - p[0]) ** 2 + (old.points[i * 3 + 1] - p[1]) ** 2 + (old.points[i * 3 + 2] - p[2]) ** 2, turn = 1 - (mesh.normals[i * 3] * n[0] + mesh.normals[i * 3 + 1] * n[1] + mesh.normals[i * 3 + 2] * n[2]), flat = (mesh.uv[i * 2] - u) ** 2 + (mesh.uv[i * 2 + 1] - v) ** 2, cost = d + turn * 4e-6 + Math.min(flat, .01) * 1e-3; if (cost < least) { least = cost; best = i; } };
    for (let x = -1; x < 2; x++) for (let y = -1; y < 2; y++) for (let z = -1; z < 2; z++) for (const i of cells.get(cell(at[0] + x, at[1] + y, at[2] + z)) ?? []) look(i); if (best < 0) for (let i = 0; i < mesh.count; i++) look(i); return best; };
  const starts = [0, 0, 0]; for (let s = 1; s < 3; s++) { const end = starts[s - 1] + STRIDES[s - 1] * count; starts[s] = end + (-end & 15); } const data = new Uint8Array(starts[2] + STRIDES[2] * count), view = new DataView(data.buffer), triangles = slots.map(() => []), low = [1e9, 1e9, 1e9], high = [-1e9, -1e9, -1e9], reach = mesh.bones.map(() => null), smooth = new Map(), own = new Int32Array(count), places = new Float32Array(count * 6); let at = 0;
  const grow = (box, p) => { for (let r = 0; r < 3; r++) { box[0][r] = Math.min(box[0][r], p[r]); box[1][r] = Math.max(box[1][r], p[r]); } };
  const oldTwist = twisted(old.points, mesh.normals, mesh.parts);
  slots.forEach((list, slot) => { for (const part of list) { const first = at, twist = twisted(part.points, part.normals, [part.triangles]); for (let i = 0; i < part.points.length / 3; i++, at++) { const p = [...part.points.subarray(i * 3, i * 3 + 3)], raw = [...part.normals.subarray(i * 3, i * 3 + 3)], long = Math.hypot(...raw) || 1, u = part.uv[i * 2], v = part.uv[i * 2 + 1]; let n = raw.map(v => v / long); if (![...p, ...n, u, v].every(Number.isFinite)) fail("file_invalid"); let twin = nearest(p, n, u, v); const straight = twist(i); if (straight && mesh.normals[twin * 3] * n[0] + mesh.normals[twin * 3 + 1] * n[1] + mesh.normals[twin * 3 + 2] * n[2] < .7) { const other = nearest(p, straight, u, v); if (!oldTwist(other)) { twin = other; n = straight; } } // What the outfit itself has stays.
      let rows = part.joints[i].map((name, k) => [boneOf(name), part.weights[i][k]]); if (!rows.length) rows = [0, 1, 2, 3].map(k => [mesh.joints[twin * 4 + k], mesh.weights[twin * 4 + k]]).filter(([, w]) => w > 0); const same = new Map(); for (const [j, w] of rows) same.set(j, (same.get(j) ?? 0) + w); rows = [...same];
      const m = turnBack(rows.reduce((total, [j, w]) => total.map((x, k) => x + all[j][k] * w), new Array(16).fill(0))), q = [0, 1, 2].map(r => m[r] * p[0] + m[4 + r] * p[1] + m[8 + r] * p[2] + m[12 + r]), t = [0, 1, 2].map(r => m[r] * n[0] + m[4 + r] * n[1] + m[8 + r] * n[2]), size = Math.hypot(...t) || 1; grow([low, high], q); places.set([...q, ...t.map(x => x / size)], at * 6);
      const near = Math.hypot(...[0, 1, 2].map(r => old.points[twin * 3 + r] - p[r])) < 2e-4 && mesh.normals[twin * 3] * n[0] + mesh.normals[twin * 3 + 1] * n[1] + mesh.normals[twin * 3 + 2] * n[2] > .7; own[at] = near ? twin : -1; const name = key(...p); smooth.set(name, (smooth.get(name) ?? [0, 0, 0]).map((x, r) => x + t[r] / size)); part.keys ??= []; part.keys.push(name);
      for (let k = 0; k < 4; k++) view.setUint8(starts[1] + at * STRIDES[1] + k, mesh.colors ? Math.round(mesh.colors[twin * 4 + k] * 255) : 255); view.setUint16(starts[1] + at * STRIDES[1] + 4, halfOf(u), true); view.setUint16(starts[1] + at * STRIDES[1] + 6, halfOf(v), true);
      rows.forEach(([j, w], k) => { view.setFloat32(starts[2] + at * STRIDES[2] + k * 4, w, true); view.setUint32(starts[2] + at * STRIDES[2] + 16 + k * 4, j, true); const b = mesh.bind[j], box = reach[j] ??= [[1e9, 1e9, 1e9], [-1e9, -1e9, -1e9]]; grow(box, [0, 1, 2].map(r => b[r] * q[0] + b[4 + r] * q[1] + b[8 + r] * q[2] + b[12 + r])); }); }
    for (const i of part.triangles) triangles[slot].push(first + i); part.first = first; } });
  for (const list of slots) for (const part of list) part.keys.forEach((name, i) => { const to = part.first + i, twin = own[to], sum = smooth.get(name), long = Math.hypot(...sum) || 1, line = twin >= 0 && mesh.tangents ? [...mesh.tangents.subarray(twin * 4, twin * 4 + 4)] : [...sum.map(v => v / long), 0]; for (let k = 0; k < 6; k++) view.setFloat32(to * 40 + k * 4, places[to * 6 + k], true); line.forEach((v, k) => view.setFloat32(to * 40 + 24 + k * 4, v, true)); });
  const box = (from, to) => ({m_Center: {x: (from[0] + to[0]) / 2, y: (from[1] + to[1]) / 2, z: (from[2] + to[2]) / 2}, m_Extent: {x: (to[0] - from[0]) / 2, y: (to[1] - from[1]) / 2, z: (to[2] - from[2]) / 2}}), index = new Uint16Array(triangles.reduce((sum, list) => sum + list.length, 0)); let next = 0;
  value.m_SubMeshes = triangles.map((list, slot) => { const row = {...value.m_SubMeshes[slot], firstByte: next * 2, indexCount: list.length, baseVertex: 0, firstVertex: 0, vertexCount: count, localAABB: box(low, high)}; index.set(list, next); next += list.length; return row; });
  value.m_IndexFormat = 0; value.m_IndexBuffer = new Uint8Array(index.buffer); value.m_VertexData.m_VertexCount = count; value.m_VertexData.m_DataSize = data; value.m_VertexData.m_Channels = value.m_VertexData.m_Channels.map((row, i) => { const [stream, offset, format, dimension] = LAYOUT[i] ?? [0, 0, 0, 0]; return {stream, offset, format, dimension}; });
  const corner = ([x, y, z]) => ({x, y, z}); value.m_BonesAABB = value.m_BonesAABB.map((row, i) => reach[i] ? {m_Min: corner(reach[i][0]), m_Max: corner(reach[i][1])} : row); value.m_LocalAABB = box(low, high); assets.replace(object, assets.pack(object, value));
}
