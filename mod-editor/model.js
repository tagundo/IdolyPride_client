// SPDX-License-Identifier: AGPL-3.0-or-later
// A character file as bones, meshes and textures, and the edits on it.
//
// Every edit starts from the untouched original and writes numbers back into the same places of the file.
// A recipe describes all edits of a mod, so that the preview and the saved file always come from the same rules.
import {grow, held} from "./figure.js";
import {AT} from "./bundle.js";
import {decodeBlock, decodeImage, encodeChanges} from "./astc.js";
import {sculpted} from "./sculpt.js";
import {widen} from "./room.js";
import {reseat, seats} from "./seat.js";

const ASTC = {48: 4, 49: 5, 50: 6, 51: 8, 66: 4, 67: 5, 68: 6, 69: 8}; // Unity's texture formats and the block size.
const fail = code => { throw new Error(code); };

// ---- Matrices of 16 numbers, column by column ----
export function compose(p, q, s) {
  const {x, y, z, w} = q; return [
    (1 - 2 * (y * y + z * z)) * s.x, 2 * (x * y + z * w) * s.x, 2 * (x * z - y * w) * s.x, 0, 2 * (x * y - z * w) * s.y, (1 - 2 * (x * x + z * z)) * s.y, 2 * (y * z + x * w) * s.y, 0,
    2 * (x * z + y * w) * s.z, 2 * (y * z - x * w) * s.z, (1 - 2 * (x * x + y * y)) * s.z, 0, p.x, p.y, p.z, 1];
}
export function multiply(a, b) {
  const out = new Array(16); for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) out[c * 4 + r] = a[r] * b[c * 4] + a[4 + r] * b[c * 4 + 1] + a[8 + r] * b[c * 4 + 2] + a[12 + r] * b[c * 4 + 3];
  return out;
}
export const IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
const turn = (a, b) => ({x: a.w * b.x + a.x * b.w + a.y * b.z - a.z * b.y, y: a.w * b.y - a.x * b.z + a.y * b.w + a.z * b.x, z: a.w * b.z + a.x * b.y - a.y * b.x + a.z * b.w, w: a.w * b.w - a.x * b.x - a.y * b.y - a.z * b.z});

const half = (view, at) => { const v = view.getUint16(at, true), e = v >> 10 & 31, m = v & 1023; return (v >> 15 ? -1 : 1) * (e ? e === 31 ? 0 : 2 ** (e - 15) * (1 + m / 1024) : 2 ** -14 * m / 1024); };
/** The way back: a number as two bytes. */
export const halfOf = value => { const sign = value < 0 || Object.is(value, -0) ? 0x8000 : 0, v = Math.abs(value); if (v >= 65520) return sign | 0x7c00; if (v < 2 ** -14) return sign | Math.round(v * 2 ** 24); let e = Math.floor(Math.log2(v)), m = Math.round((v / 2 ** e - 1) * 1024); if (m === 1024) { m = 0; e++; } return sign | e + 15 << 10 | m; };
const SIZES = {0: 4, 1: 2, 2: 1, 3: 1, 4: 2, 5: 2, 6: 1, 7: 1, 8: 2, 9: 2, 10: 4, 11: 4};
const number = (view, at, format) => format === 0 ? view.getFloat32(at, true) : format === 1 ? half(view, at) : format === 2 ? view.getUint8(at) / 255 : format === 3 ? view.getInt8(at) / 127
  : format === 4 ? view.getUint16(at, true) / 65535 : format === 5 ? view.getInt16(at, true) / 32767 : format === 6 ? view.getUint8(at) : format === 7 ? view.getInt8(at)
  : format === 8 ? view.getUint16(at, true) : format === 9 ? view.getInt16(at, true) : format === 10 ? view.getUint32(at, true) : view.getInt32(at, true);

/** Where each stream of the points begins, and how long one point is in it. */
export function layoutOf(channels, count) {
  const strides = [0, 0, 0, 0], starts = [0, 0, 0, 0]; for (const c of channels) if (c.dimension) strides[c.stream] += SIZES[c.format] * (c.dimension & 15); let size = 0;
  for (let s = 0; s < 4; s++) { if (s) { const end = starts[s - 1] + strides[s - 1] * count; starts[s] = end + (-end & 15); } if (strides[s]) size = starts[s] + strides[s] * count; } return {strides, starts, size};
}
function readMesh(assets, object) {
  const mesh = assets.read(object), data = mesh.m_VertexData, count = data.m_VertexCount, raw = data.m_DataSize;
  if (!count || !raw.length || raw.length < count * 12) fail("model_mesh_unsupported");
  const view = new DataView(raw.buffer, raw.byteOffset, raw.length), channels = data.m_Channels, {strides, starts} = layoutOf(channels, count), thick = channels[3]?.dimension > 0 && channels[3].format === 1;
  const colour = (colors, first, last) => { const c = channels[3]; if (!c?.dimension || c.format > 2) return; for (let i = 0; i < count; i++) for (let k = first; k < last; k++) { const at = starts[c.stream] + i * strides[c.stream] + c.offset + k * SIZES[c.format], v = colors[i * 4 + k]; if (c.format === 2) view.setUint8(at, Math.round(Math.min(1, v) * 255)); else if (c.format === 1) view.setUint16(at, halfOf(v), true); else view.setFloat32(at, v, true); } };
  const channel = (index, width) => { const c = channels[index]; if (!c || !c.dimension) return null; const size = c.dimension & 15, out = new Float32Array(count * width);
    for (let i = 0; i < count; i++) for (let k = 0; k < Math.min(size, width); k++) out[i * width + k] = number(view, starts[c.stream] + i * strides[c.stream] + c.offset + k * SIZES[c.format], c.format); return out; };
  if (channels[0].format !== 0) fail("model_mesh_unsupported");
  const wide = mesh.m_IndexFormat === 1, index = mesh.m_IndexBuffer, indexView = new DataView(index.buffer, index.byteOffset, index.length);
  const joints = channel(13, 4); let weights = channel(12, 4); if (joints && !weights) { weights = new Float32Array(count * 4); for (let i = 0; i < count; i++) weights[i * 4] = 1; }
  return {name: mesh.m_Name, count, mixed: strides[0] === 40 && strides[1] === (thick ? 12 : 8) && strides[2] === 32, thick, positions: channel(0, 3), normals: channel(1, 3), tangents: channel(2, 4), colors: channel(3, 4), uv: channel(4, 2), uv1: channel(5, 2), weights, joints, blends: mesh.m_Shapes.channels.length, shapes: mesh.m_Shapes,
    bindRows: mesh.m_BindPose, bind: mesh.m_BindPose.map(m => [m.e00, m.e10, m.e20, m.e30, m.e01, m.e11, m.e21, m.e31, m.e02, m.e12, m.e22, m.e32, m.e03, m.e13, m.e23, m.e33]),
    parts: mesh.m_SubMeshes.map(part => { const step = wide ? 4 : 2, out = new Uint32Array(part.indexCount); for (let i = 0; i < part.indexCount; i++) out[i] = part.baseVertex + (wide ? indexView.getUint32(part.firstByte + i * 4, true) : indexView.getUint16(part.firstByte + i * 2, true)); return out; }),
    paint: colors => colour(colors, 0, 3), width: colors => colour(colors, 3, 4),
    cut: parts => mesh.m_SubMeshes.forEach((part, s) => parts[s].forEach((v, i) => { if (wide) indexView.setUint32(part.firstByte + i * 4, v - part.baseVertex, true); else indexView.setUint16(part.firstByte + i * 2, v - part.baseVertex, true); })),
    write: positions => { for (let i = 0; i < count; i++) for (let k = 0; k < 3; k++) view.setFloat32(starts[0] + i * strides[0] + channels[0].offset + k * 4, positions[i * 3 + k], true); },
    hold: (weights, joints) => { const [w, j] = [channels[12], channels[13]]; if (w?.format !== 0 || (w.dimension & 15) !== 4 || (j.dimension & 15) !== 4 || j.format !== 10 && j.format !== 11) fail("model_mesh_unsupported"); for (let i = 0; i < count; i++) for (let k = 0; k < 4; k++) { view.setFloat32(starts[w.stream] + i * strides[w.stream] + w.offset + k * 4, weights[i * 4 + k], true); view.setUint32(starts[j.stream] + i * strides[j.stream] + j.offset + k * 4, joints[i * 4 + k], true); } },
    light: (normals, tangents) => { for (const [at, data, width] of [[1, normals, 3], [2, tangents, 4]]) { const c = channels[at]; if (data && c?.dimension && c.format === 0) for (let i = 0; i < count; i++) for (let k = 0; k < 3; k++) view.setFloat32(starts[c.stream] + i * strides[c.stream] + c.offset + k * 4, data[i * width + k], true); } }};
}

/** The components of an outfit. Their numbers are the same in every file; some files name them in another one only. */
export const SCRIPTS = {ActorSwingDynamicBone: -7820338290221315876n, ActorSwingStaticBone: 5248081944033994158n, ActorSwingChain: 1550295825736583386n, ActorSwingBreastBone: 2421588433596668349n, VLActorExpressionBone: -4294375391404955221n};
const KNOWN = new Map(Object.entries(SCRIPTS).map(([name, id]) => [id, name]));

export class Model {
  constructor(bundle) {
    this.bundle = bundle; const assets = this.assets = bundle.assets[0], of = type => assets.objects.filter(object => object.type === type);
    const names = new Map(of("GameObject").map(object => [object.id, assets.read(object).m_Name])), scripts = new Map(of("MonoScript").map(object => [object.id, assets.read(object).m_ClassName]));
    this.bones = new Map(of("Transform").map(object => { const node = assets.read(object); return [object.id, {id: object.id, name: names.get(node.m_GameObject.m_PathID), parent: node.m_Father.m_PathID, node,
      p: {...node.m_LocalPosition}, q: {...node.m_LocalRotation}, s: {...node.m_LocalScale}}]; }));
    const holders = new Map([...this.bones.values()].map(bone => [bone.node.m_GameObject.m_PathID, bone.id])); this.byName = new Map([...this.bones.values()].map(bone => [bone.name, bone])); this.owner = names;
    this.scripts = of("MonoBehaviour").map(object => [object.id, assets.read(object)]).map(([id, value]) => ({id, kind: scripts.get(value.m_Script.m_PathID) ?? KNOWN.get(value.m_Script.m_PathID), bone: names.get(value.m_GameObject.m_PathID), owner: holders.get(value.m_GameObject.m_PathID), value})); this.owners = new Map(this.scripts.map(row => [row.id, row.bone]));
    this.textures = new Map(of("Texture2D").map(object => { const t = assets.read(object), raw = t.m_StreamData.size ? bundle.stream(t.m_StreamData) : t["image data"], block = ASTC[t.m_TextureFormat]; const levels = []; let at = 0;
      if (block) for (let level = 0; level < t.m_MipCount; level++) { const width = Math.max(1, t.m_Width >> level), height = Math.max(1, t.m_Height >> level), size = Math.ceil(width / block) * Math.ceil(height / block) * 16; levels.push({width, height, raw: raw.subarray(at, at += size)}); }
      return [object.id, {name: t.m_Name, width: t.m_Width, height: t.m_Height, block, levels, raw, srgb: t.m_ColorSpace === 1}]; }));
    const plain = rows => Object.fromEntries(rows.map(({first, second}) => [first, second]));
    const materials = new Map(of("Material").map(object => { const m = assets.read(object), {m_TexEnvs, m_Floats, m_Colors} = m.m_SavedProperties, slots = {}, places = {};
      for (const {first, second} of m_TexEnvs) { places[first] = [second.m_Scale.x, second.m_Scale.y, second.m_Offset.x, second.m_Offset.y]; if (this.textures.has(second.m_Texture.m_PathID)) slots[first] = this.textures.get(second.m_Texture.m_PathID); }
      return [object.id, {name: m.m_Name, slots, places, shader: m.m_Shader.m_PathID, keywords: m.m_ValidKeywords ?? [], floats: plain(m_Floats), colors: plain(m_Colors), queue: m.m_CustomRenderQueue}]; }));
    this.materials = [...materials.values()]; const meshes = new Map(of("Mesh").map(object => [object.id, readMesh(assets, object)]));
    this.meshes = of("SkinnedMeshRenderer").map(object => assets.read(object)).filter(r => meshes.has(r.m_Mesh.m_PathID)).map(renderer => ({...meshes.get(renderer.m_Mesh.m_PathID), renderer,
      bones: renderer.m_Bones.map(bone => bone.m_PathID), materials: renderer.m_Materials.map(material => materials.get(material.m_PathID) ?? {name: "", slots: {}})}));
    if (!this.meshes.length) fail("model_mesh_unsupported");
  }

  /** World matrices of all bones; ``pose`` may replace the turn of a bone by name, ``root`` places the whole file. */
  world(root = IDENTITY, pose = {}) {
    const out = new Map(), of = bone => { if (!out.has(bone.id)) { const parent = this.bones.get(bone.parent), q = pose[bone.name] ? turn(bone.q, pose[bone.name]) : bone.q; out.set(bone.id, multiply(parent ? of(parent) : root, compose(bone.p, q, bone.s))); } return out.get(bone.id); };
    for (const bone of this.bones.values()) of(bone); return out;
  }

  /** The points of a mesh under the shapes of a face: hash of a shape's name to its strength in percent. */
  mold(mesh, strengths) {
    const {channels, shapes, vertices, fullWeights} = mesh.shapes, out = mesh.positions.slice(); mesh.moulds ??= new Map(channels.map(row => [row.nameHash, row]));
    for (const [hash, strength] of strengths) { const row = mesh.moulds.get(hash); if (!row) continue; row.places ??= (({firstVertex, vertexCount}) => Array.from({length: vertexCount}, (_, i) => { const {index, vertex} = vertices[firstVertex + i]; return [index * 3, vertex.x, vertex.y, vertex.z]; }))(shapes[row.frameIndex + row.frameCount - 1]);
      const share = strength / fullWeights[row.frameIndex + row.frameCount - 1]; for (const [at, x, y, z] of row.places) { out[at] += x * share; out[at + 1] += y * share; out[at + 2] += z * share; } }
    return out;
  }

  // ---- Edits. ``reset`` returns to the original; ``commit`` writes the present state into the file. ----

  reset() { for (const bone of this.bones.values()) { bone.p = {...bone.node.m_LocalPosition}; bone.q = {...bone.node.m_LocalRotation}; bone.s = {...bone.node.m_LocalScale}; } for (const mesh of this.meshes) { mesh.positions = (mesh.original ??= mesh.positions).slice(); [mesh.normals, mesh.tangents] = mesh.facing ??= [mesh.normals, mesh.tangents]; mesh.bind = (mesh.originalBind ??= mesh.bind).map(matrix => matrix.slice()); } }

  /** This outfit on the skeleton of another character. The body takes the wearer's bones; skirts, ribbons and other parts
   *  keep the cut of the outfit, in the size of the wearer. The game's own outfits of one kind differ in the same way. */
  fit(wearer) {
    const height = model => { const world = model.world(), head = model.byName.get("Head"); return head ? world.get(head.id)[13] : 1; }, size = height(wearer) / height(this);
    const same = (a, b) => ["x", "y", "z"].every(axis => Math.abs(a[axis] - b[axis]) < 1e-4), take = (bone, from) => { bone.p = {...from.m_LocalPosition}; bone.q = {...from.m_LocalRotation}; bone.s = {...from.m_LocalScale}; };
    for (const bone of this.bones.values()) { const other = wearer.byName.get(bone.name); if (!this.bones.has(bone.parent) || /^Geo_/.test(bone.name)) continue;
      if (BODY.test(bone.name)) { if (other) take(bone, other.node); continue; }
      // Some parts hang exactly on a joint of the body, for example a skirt on the hip joints.
      const joint = [...this.bones.values()].find(item => item !== bone && item.parent === bone.parent && BODY.test(item.name) && wearer.byName.has(item.name) && same(item.node.m_LocalPosition, bone.node.m_LocalPosition));
      if (joint && !same(bone.node.m_LocalPosition, {x: 0, y: 0, z: 0})) bone.p = {...wearer.byName.get(joint.name).node.m_LocalPosition}; else for (const axis of ["x", "y", "z"]) bone.p[axis] *= size; }
    for (const mesh of this.meshes) { mesh.positions = mesh.positions.map(value => value * size); for (const matrix of mesh.bind) for (const at of [12, 13, 14]) matrix[at] *= size; } // The cloth around the bones, too.
    this.wearer = wearer;
  }

  /** The difference of two bodies, from body.js, on top of ``fit``. */
  follow({moves, hangs}) { for (const [name, by] of hangs) { const bone = this.byName.get(name); for (const axis of ["x", "y", "z"]) bone.p[axis] += by[axis]; } const [mesh] = this.meshes; for (let i = 0; i < moves.length; i++) mesh.positions[i] += moves[i]; }

  /** ``values`` holds a share for each of MEASURES, for example .1 for ten per cent more. */
  measure(values) {
    const share = key => held(key, values[key]);
    const mesh = this.meshes[0], names = mesh.bones.map(id => this.bones.get(id)?.name ?? ""), world = this.#bindWorld(mesh), change = new Float32Array(mesh.positions.length); let changed = false;
    for (const [key, row] of Object.entries(MEASURES)) { const by = share(key); if (!by || !row.around) continue; changed = true;
      const members = names.map(name => row.around.test(name)), {sides = [1, 1, 1, 1]} = row;
      for (let i = 0; i < mesh.count; i++) for (let k = i * 4; k < i * 4 + 4; k++) { const part = mesh.weights[k], joint = mesh.joints[k]; if (!part || !members[joint]) continue;
        const m = world.get(names[joint]), axis = [m[0], m[1], m[2]], out = m[12] < 0 ? -1 : 1, d = [0, 1, 2].map(r => mesh.positions[i * 3 + r] - m[12 + r]), along = d[0] * axis[0] + d[1] * axis[1] + d[2] * axis[2];
        for (let r = 0; r < 3; r++) { const move = d[r] - along * axis[r]; change[i * 3 + r] += part * move * ((1 + by) ** (r === 0 ? sides[move * out > 0 ? 0 : 1] : r === 2 ? sides[move > 0 ? 2 : 3] : 1) - 1); } } }
    if (changed) for (let i = 0; i < change.length; i++) mesh.positions[i] += change[i];
    for (const [key, row] of Object.entries(MEASURES)) { const by = share(key); if (!by || !row.along) continue; let down = 0;
      for (const bone of this.bones.values()) if (row.along.test(bone.name)) { const before = Math.hypot(bone.p.x, bone.p.y, bone.p.z); for (const axis of ["x", "y", "z"]) bone.p[axis] *= 1 + by; if (/^Left/.test(bone.name)) down += before * by; }
      if (key === "leg") { const hips = this.byName.get("Hips"); if (hips) hips.p.y += down; } } // The feet stay on the floor.
  }

  /** Bones of the mesh as they were when the mesh was made: the bind matrices, turned round. */
  #bindWorld(mesh) {
    const out = new Map(); mesh.bones.forEach((id, i) => { const b = mesh.bind[i], m = new Array(16).fill(0), s = [0, 1, 2].map(r => b[r] ** 2 + b[4 + r] ** 2 + b[8 + r] ** 2);
      for (let r = 0; r < 3; r++) for (let c = 0; c < 3; c++) m[c + r * 4] = b[c * 4 + r] / s[r];
      for (let r = 0; r < 3; r++) m[12 + r] = -(m[r] * b[12] + m[4 + r] * b[13] + m[8 + r] * b[14]); m[15] = 1;
      for (let c = 0; c < 3; c++) { const size = Math.hypot(m[c * 4], m[c * 4 + 1], m[c * 4 + 2]) || 1; for (let r = 0; r < 3; r++) m[c * 4 + r] /= size; } out.set(this.bones.get(id)?.name, m); }); return out;
  }

  /** The parts that swing, by kind: a skirt, a ribbon and so on. */
  swings() { const groups = new Map(); for (const {kind, rows} of this.strands()) { if (!groups.has(kind)) groups.set(kind, []); groups.get(kind).push(...rows); } return groups; }

  /** The single strands: bones of one kind that hang on each other. ``name`` is the first bone. */
  strands() {
    if (this.hanging) return this.hanging; const rows = new Map(); for (const row of this.scripts) if (row.kind === "ActorSwingDynamicBone" && !OWN.test(row.bone)) rows.set(row.bone, row); const found = new Map();
    for (const row of rows.values()) { const kind = swingKind(row.bone); let top = row.bone; for (let up = this.bones.get(this.byName.get(top)?.parent); up && rows.has(up.name) && swingKind(up.name) === kind; up = this.bones.get(up.parent)) top = up.name; if (!found.has(top)) found.set(top, {name: top, kind, rows: []}); found.get(top).rows.push(row); }
    return this.hanging = [...found.values()];
  }

  /** What else moves with the outfit: swinging flesh of the body (``chest``, ``hip``, ``flesh`` of arms and legs), the balls of the body that
   *  cloth meets (``collider``), the links between the strands of a skirt (``link``) and the sleeves of a furisode (``furisode``). */
  others() {
    if (this.extra) return this.extra; const out = [], named = new Map(), add = (kind, name, row) => { const key = kind + "/" + name; if (named.has(key)) named.get(key).rows.push(row); else { const group = {name, kind, rows: [row]}; named.set(key, group); out.push(group); } };
    const rows = new Map(); for (const row of this.scripts) if (row.kind === "ActorSwingDynamicBone" && OWN.test(row.bone)) rows.set(row.bone, row);
    for (const row of rows.values()) { const kind = fleshOf(row.bone); let top = row.bone; for (let up = this.bones.get(this.byName.get(top)?.parent); up && rows.has(up.name) && fleshOf(up.name) === kind; up = this.bones.get(up.parent)) top = up.name; add(kind, top, row); }
    for (const row of this.scripts) { const kind = OTHER[row.kind]; if (kind && row.bone) add(kind, kind === "chest" ? "Breast" : row.bone, row); }
    return this.extra = out;
  }

  /** ``values`` (see ``swaysOf``) for each bone: what is said for its kind and for its strand adds up. */
  #sways(values) { const out = new Map(); for (const {name, kind, rows} of this.strands()) { const [all, own] = [values[kind], values[kind + "/" + name]]; if (!all && !own) continue; const sum = {}; for (const key of Object.keys(SWAY)) sum[key] = Math.max(SWAY[key][0], Math.min(SWAY[key][1], (Number(all?.[key]) || 0) + (Number(own?.[key]) || 0))); if (Object.values(sum).some(Boolean)) for (const row of rows) out.set(row.bone, sum); } return out; }

  /** ``values`` for each script of ``others`` by its id, within what TUNE allows, with the numbers of ``feel`` for flesh where it has them. */
  #tunes(values) {
    const out = new Map(); for (const {name, kind, rows} of this.others()) { const sum = {}; for (const [key, [low, high]] of Object.entries(TUNE[kind])) { const v = Math.max(low, Math.min(high, (Number(values[kind]?.[key]) || 0) + (Number(values[kind + "/" + name]?.[key]) || 0))); if (v) sum[key] = v; }
      for (const row of rows) { const from = FLESH.has(kind) && this.feel ? feelOf(this.feel, row) : null; if (from || Object.keys(sum).length) out.set(row.id, {kind, sum, from}); } }
    return out;
  }

  /** The shape of the hanging parts: longer, thicker and further out, for the bones and the cloth on them. */
  hang(values) {
    const sways = this.#sways(values); if (![...sways.values()].some(row => row.length || row.thick || row.flare)) return;
    for (const bone of this.bones.values()) { const parent = this.bones.get(bone.parent), by = parent && sways.get(parent.name)?.length; if (by && sways.has(bone.name)) for (const axis of ["x", "y", "z"]) bone.p[axis] *= 1 + by; }
    for (const mesh of this.meshes) { if (!mesh.weights) continue; const world = this.#bindWorld(mesh), names = mesh.bones.map(id => this.bones.get(id)?.name ?? "");
      const next = mesh.positions.slice(); for (let i = 0; i < mesh.count; i++) for (let k = i * 4; k < i * 4 + 4; k++) { const part = mesh.weights[k], name = names[mesh.joints[k]], sway = part && sways.get(name); if (!sway || !sway.length && !sway.thick) continue;
        const m = world.get(name), d = [0, 1, 2].map(r => mesh.positions[i * 3 + r] - m[12 + r]), along = d[0] * m[0] + d[1] * m[1] + d[2] * m[2]; for (let r = 0; r < 3; r++) next[i * 3 + r] += part * (along * m[r] * sway.length + (d[r] - along * m[r]) * sway.thick); }
      mesh.positions = next; }
    const flared = this.strands().filter(({name}) => sways.get(name)?.flare); if (!flared.length) return; const world = this.world();
    for (const {name, rows} of flared) { const bone = this.byName.get(name), up = this.bones.get(bone.parent), at = world.get(bone.id), holder = up && world.get(up.id); let limb = up; while (limb && !BODY.test(limb.name) && this.bones.has(limb.parent)) limb = this.bones.get(limb.parent); const from = limb && world.get(limb.id), child = [...this.bones.values()].find(row => row.parent === bone.id && rows.some(item => item.bone === row.name)), end = child && world.get(child.id); if (!holder || !from || !end) continue; // Seen from the bone of the body: helpers sit at the same place.
      const out = [at[12] - from[12], 0, at[14] - from[14]], size = Math.hypot(...out), down = [0, 1, 2].map(r => end[12 + r] - at[12 + r]), long = Math.hypot(...down); if (size < .012 || long < 1e-6) continue; // In the middle there is no outside.
      const axis = cross(down.map(v => v / long), out.map(v => v / size)), way = Math.hypot(...axis); if (way < .05) continue; const half = sways.get(name).flare * FLARE / 2, turn = [...axis.map(v => v / way * Math.sin(half)), Math.cos(half)], above = turnOf(holder), own = times(back(above), times(turn, times(above, [bone.q.x, bone.q.y, bone.q.z, bone.q.w]))); ["x", "y", "z", "w"].forEach((key, i) => { bone.q[key] = own[i]; }); }
  }

  /** How the hanging parts move, written into the file. */
  swing(values) {
    const set = (owner, key, value) => { if (owner[key] !== value) this.assets.set(owner, key, value); }, sways = this.#sways(values);
    for (const {rows} of this.strands()) for (const {bone, value} of rows) { const sway = sways.get(bone); if (!sway) continue; const next = swayed(value, sway); for (const key of ["damping", "stiffness", "spring", "mass"]) if (key in value) set(value, key, next[key]); if (value.dynamicCollider) set(value.dynamicCollider, "float_A", next.dynamicCollider.float_A); for (const axis of SIDES) for (const end of ["x", "y"]) set(value.limitInfo[axis], end, next.limitInfo[axis][end]); }
    const tunes = this.#tunes(values); for (const row of this.scripts) { const tune = tunes.get(row.id); if (tune) write(row.value, tunedOf(row.value, tune), set); }
  }

  /** The numbers of a swinging part with the change that the page shows now; the file keeps its own until ``swing``. */
  swayOf({id, kind, bone, value}) {
    const values = this.tuned ?? {}; if (this.tunedFor !== values || this.feltFor !== this.feel) { this.tunedFor = values; this.feltFor = this.feel; this.tunedBones = this.#sways(values); this.tunedRows = this.#tunes(values); }
    const tune = this.tunedRows.get(id); if (tune) return tunedOf(value, tune); const sway = kind === "ActorSwingDynamicBone" && this.tunedBones.get(bone); return sway ? {...value, ...swayed(value, sway)} : value;
  }

  // The simple bodies that keep the cloth off (ActorSwingStaticBone) stay those of the outfit: they follow its cut, not the character.
  commit() {
    let changed = false; for (const bone of this.bones.values()) for (const [key, now] of [["m_LocalPosition", bone.p], ["m_LocalRotation", bone.q], ["m_LocalScale", bone.s]]) for (const axis of Object.keys(now)) if (bone.node[key][axis] !== now[axis]) { this.assets.set(bone.node[key], axis, now[axis]); changed = true; }
    for (const mesh of this.meshes) { if (mesh.original && mesh.positions.some((v, i) => v !== mesh.original[i])) { mesh.write(mesh.positions); if (mesh.facing && mesh.normals !== mesh.facing[0]) mesh.light(mesh.normals, mesh.tangents); changed = true; } if (mesh.held) { mesh.hold(mesh.weights, mesh.joints); changed = true; }
      if (this.wearer) mesh.bind.forEach((matrix, i) => ["e03", "e13", "e23"].forEach((key, r) => this.assets.set(mesh.bindRows[i], key, matrix[12 + r])));
      const box = mesh.renderer.m_AABB; if (changed) for (const axis of ["x", "y", "z"]) this.assets.set(box.m_Extent, axis, box.m_Extent[axis] * 1.2); } // A larger box: the game hides what is outside the picture.
  }

  /** The names under which the game looks for the file; the mod of another outfit takes the wearer's. */
  rename(name, cab) { this.bundle.rename(name, cab); }
}

// The bones of the body itself. All characters have them; every other bone belongs to the outfit.
export const BODY = /^(Reference|Move|LookAt|Hips|Pelvis|Spine\d?|Neck|Head|IK.*|.*_DIS|(Left|Right)(Shoulder|Arm|ForeArm|Hand|Hand\d?_?[EIH]?|Hand(Thumb|Index|Middle|Ring|Pinky)\d|UpLeg|Leg|Foot|ToeBase|Bust\d.*|Hip\d.*)(_[HEI])?)$/;

export const MEASURES = {
  chest: {}, waist: {}, hip: {}, // These grow as the bodies of the idols differ, see figure.js.
  shoulder: {along: /^(Left|Right)Arm$/}, upperArm: {around: /^(Left|Right)Arm(_H)?$/}, lowerArm: {around: /^(Left|Right)ForeArm(_H)?$/}, thigh: {around: /^(Left|Right)UpLeg$/, sides: [1.6, .95, .65, .8]}, calf: {around: /^(Left|Right)Leg(_H)?$/, sides: [1.2, 1.15, .75, .9]}, // ``sides``: outwards, inwards, to the front, to the back.
  torso: {along: /^(Spine\d?|Neck)$/}, arm: {along: /^(Left|Right)(ForeArm|Hand)$/}, leg: {along: /^(Left|Right)(Leg|Foot)$/},
};

const KINDS = [["charm", /Skirt(Acc|Bow)|HairAcc|HairChain|Decorat|Accessor|Toy|Prop\d|Bell|Ball|Cherry|Flower|Bead|Metal|Object|Zip/], ["skirt", /Skirt/i], ["necklace", /Nec[hk]lace|NeckLet|Pendant|NeckHanging|Stethoscope/i], ["tie", /Tie|Scarf|Muffler/i], ["sock", /Sock|LegWear|Banderole/], ["ear", /^(Left|Right)?(Front|Back|Side|Hair)*Ear/], ["ribbon", /Bow|Ribbon/],
  ["strap", /Strap|String|Rope|[Cc]hain|Hanging|Streamer|[Ll]ace|Belt/], ["hair", /Hair|Bang|Pony|Braid|Twin/i], ["sleeve", /Sleeve|Cuff|Furisode/i], ["coat", /Coat|Jacket|Cape|Mant|Cloak|Haori|Hood/i], ["shirt", /Shirt|Blouse|Hem|Frill|Collar|Cloth/i], ["wing", /Wing/], ["tail", /Tail/i]];
const OWN = /[Bb]ust|Breast|^(Left|Right)Hip\d|Skin/; // Parts of the body, not of the outfit.
const fleshOf = bone => /[Bb]ust|Breast/.test(bone) ? "chest" : /^(Left|Right)Hip\d/.test(bone) ? "hip" : "flesh";
const OTHER = {ActorSwingBreastBone: "chest", ActorSwingStaticBone: "collider", ActorSwingChain: "link", VLActorRigFurisodeBone: "furisode"}, FLESH = new Set(["chest", "hip", "flesh"]);
/** What can be changed for each kind of ``others``, as in SWAY. Flesh can swing less, down to not at all, and keep more or less distance;
 *  more swing comes only from another official outfit (``feel``), never beyond what the game itself gives. */
export const TUNE = {...Object.fromEntries([...FLESH].map(kind => [kind, {soft: [-1, 1], spring: [-1, 1], range: [-1, 1], ball: [-1, 1]}])), collider: {ball: [-1, 1]}, link: {ball: [-1, 1]}, furisode: {soft: [-1, 1], range: [-1, 1]}};
export const swingKind = bone => KINDS.find(([, test]) => test.test(bone))?.[0] ?? "other";
/** What can be changed on a hanging part, with the least and the most of each. 0 is the original. */
export const SWAY = {length: [-.7, 1], thick: [-.7, 1], flare: [-1, 1], soft: [-1, 1], spring: [-1, 1], mass: [-1, 1], range: [-1, 1], ball: [-1, 1]};
const FLARE = 40 * Math.PI / 180, FORMER = {other: ["charm", "strap", "sock", "wing", "other"], ribbon: ["ribbon", "necklace"], ear: ["ear", "sock"]}; // What the first version called by one name.
/** The changes of a recipe: ``sway`` holds them by kind ("skirt") and by strand ("skirt/LeftFrontSkirt1_S"); ``length`` and ``swing`` are from the first version. */
export function swaysOf({sway = {}, length = {}, swing = {}}) {
  const out = {}, add = (name, change) => { const row = out[name] ??= {}; for (const [key, value] of Object.entries(change)) if (SWAY[key] && Number(value)) row[key] = (row[key] ?? 0) + Number(value); };
  for (const [kind, value] of Object.entries(length)) for (const name of FORMER[kind] ?? [kind]) add(name, {length: (Number(value) || 1) - 1}); for (const [kind, {soft, range} = {}] of Object.entries(swing)) for (const name of FORMER[kind] ?? [kind]) add(name, {soft, range}); for (const [name, change] of Object.entries(sway)) add(name, change ?? {}); return out;
}
/** The turn around an axis; its length is the angle. */
export const about = v => { const size = Math.hypot(...v), s = size ? Math.sin(size / 2) / size : 0; return [v[0] * s, v[1] * s, v[2] * s, Math.cos(size / 2)]; };
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
export const back = q => [-q[0], -q[1], -q[2], q[3]];
export const times = (a, b) => [a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1], a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0], a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3], a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2]];
/** The turn in a matrix, without its size. */
export function turnOf(m) { const c = [0, 4, 8].map(at => { const size = Math.hypot(m[at], m[at + 1], m[at + 2]) || 1; return [m[at] / size, m[at + 1] / size, m[at + 2] / size]; }), [[a, d, g], [b, e, h], [i, f, k]] = c, sum = a + e + k; if (sum > 0) { const s = Math.sqrt(sum + 1) * 2; return [(h - f) / s, (i - g) / s, (d - b) / s, s / 4]; } if (a > e && a > k) { const s = Math.sqrt(1 + a - e - k) * 2; return [s / 4, (b + d) / s, (i + g) / s, (h - f) / s]; } if (e > k) { const s = Math.sqrt(1 + e - a - k) * 2; return [(b + d) / s, s / 4, (f + h) / s, (i - g) / s]; } const s = Math.sqrt(1 + k - a - e) * 2; return [(i + g) / s, (f + h) / s, s / 4, (d - b) / s]; }

// ---- Colours. The same rule runs here for the file and in the shader for the preview. ----

const LINEAR = Float32Array.from({length: 256}, (_, v) => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
const STEPS = 4096, GAMMA = Uint8Array.from({length: STEPS + 1}, (_, i) => { const v = i / STEPS; return Math.round(255 * (v <= 0.0031308 ? v * 12.92 : 1.055 * v ** (1 / 2.4) - 0.055)); });
export const toLab = (r, g, b) => labOf(LINEAR[r], LINEAR[g], LINEAR[b]);
function labOf(r, g, b) {
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b), m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b), s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s, 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s, 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s];
}
const byte = v => GAMMA[v <= 0 ? 0 : v >= 1 ? STEPS : Math.round(v * STEPS)];
export const toRgb = (L, a, b) => linearOf(L, a, b).map(byte);
function linearOf(L, a, b) {
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3, m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3, s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3;
  return [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s, -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s];
}
const smooth = (a, b, v) => { v = Math.max(0, Math.min(1, (v - a) / (b - a))); return v * v * (3 - 2 * v); };

// Skin, from pale to flushed, as a line between two colours. A change of cloth leaves it alone, unless skin was chosen.
const SKIN = [[253, 230, 221], [236, 150, 130]].map(color => toLab(...color)), LINE = [SKIN[1][1] - SKIN[0][1], SKIN[1][2] - SKIN[0][2]];
const skinDistance = (a, b) => { const x = a - SKIN[0][1], y = b - SKIN[0][2], at = Math.max(0, Math.min(1, (x * LINE[0] + y * LINE[1]) / (LINE[0] ** 2 + LINE[1] ** 2))); return Math.hypot(x - at * LINE[0], y - at * LINE[1]); };
const notSkin = lab => Math.max(smooth(0.012, 0.03, skinDistance(lab[1], lab[2])), 1 - smooth(0.55, 0.68, lab[0]));
export const isSkin = (r, g, b) => notSkin(toLab(r, g, b)) < .5;
export const SKIN_LINE = [SKIN[0][1], SKIN[0][2], ...LINE];

/** The numbers of one colour change: ``from`` and ``to`` are [r, g, b], ``range`` 0.01-0.3 says how near a colour must be. */
export function colorRule({from, to, range}) {
  const f = toLab(...from), t = toLab(...to), chroma = Math.hypot(f[1], f[2]), turned = chroma > 0.04, d = chroma * chroma; let re = 1, im = 0;
  if (turned) { re = (t[1] * f[1] + t[2] * f[2]) / d; im = (t[2] * f[1] - t[1] * f[2]) / d; const size = Math.hypot(re, im); if (size > 4) { re *= 4 / size; im *= 4 / size; } }
  return {from: f, light: 0.12, keepSkin: notSkin(f) > 0.5, range: Math.max(0.01, Math.min(0.3, Number(range) || 0.06)), re, im, addA: turned ? 0 : t[1] - f[1], addB: turned ? 0 : t[2] - f[2],
    dark: t[0] < f[0], scale: t[0] < f[0] ? t[0] / Math.max(f[0], 0.01) : (1 - t[0]) / Math.max(1 - f[0], 0.01)};
}
const weightOf = (rule, lab) => (rule.keepSkin ? notSkin(lab) : 1) * (1 - smooth(rule.range * 0.7, rule.range * 1.15, Math.hypot(lab[1] - rule.from[1], lab[2] - rule.from[2]) + rule.light * Math.abs(lab[0] - rule.from[0])));
const moved = (rule, lab, base) => { const share = base > 0.01 ? Math.min(1.5, lab[0] / base) : 1; return [rule.dark ? lab[0] * rule.scale : 1 - (1 - lab[0]) * rule.scale, lab[1] * rule.re - lab[2] * rule.im + rule.addA * share, lab[1] * rule.im + lab[2] * rule.re + rule.addB * share]; };

/** Recolours ``pixels``. ``base`` decides which texels change: for the shade picture that is the colour picture. */
export function recolor(pixels, base, rules) {
  const known = new Map(), words = new Uint32Array(pixels.buffer, pixels.byteOffset, pixels.length >> 2), keys = base === pixels ? words : new Uint32Array(base.buffer, base.byteOffset, base.length >> 2);
  for (let i = 0; i < words.length; i++) { const color = words[i] & 0xffffff, key = keys[i] & 0xffffff, id = color * 16777216 + key; let next = known.get(id);
    if (next === undefined) { const start = toLab(key & 255, key >> 8 & 255, key >> 16); let lab = toLab(color & 255, color >> 8 & 255, color >> 16), now = start, any = false;
      for (const rule of rules) { const w = weightOf(rule, now); if (w <= 0) continue; any = true; const to = moved(rule, lab, now[0]), own = moved(rule, now, now[0]); lab = lab.map((v, k) => v + (to[k] - v) * w); now = now.map((v, k) => v + (own[k] - v) * w); }
      if (any) { const [r, g, b] = toRgb(...lab); next = r | g << 8 | b << 16; } else next = color; if (known.size < 400000) known.set(id, next); }
    if (next !== color) words[i] = (words[i] & 0xff000000 | next) >>> 0; }
  return pixels;
}

/** The shade of a new lit side: every texel changes as its lit colour did, by the rule of a colour change. */
export function reshade({next, base, shade, size, own}) {
  const out = shade.slice(), known = new Map(), key = (pixels, i) => pixels[i] | pixels[i + 1] << 8 | pixels[i + 2] << 16;
  for (let y = 0; y < own.height; y++) for (let x = 0; x < own.width; x++) { const to = (y * own.width + x) * 4, from = (Math.floor(y * size.height / own.height) * size.width + Math.floor(x * size.width / own.width)) * 4; if (Math.abs(next[from] - base[from]) <= 2 && Math.abs(next[from + 1] - base[from + 1]) <= 2 && Math.abs(next[from + 2] - base[from + 2]) <= 2) continue;
    const id = key(base, from) * 16777216 + key(next, from); let rule = known.get(id); if (!rule) { rule = colorRule({from: base.subarray(from, from + 3), to: next.subarray(from, from + 3)}); if (known.size < 400000) known.set(id, rule); }
    const [r, g, b] = toRgb(...moved(rule, toLab(shade[to], shade[to + 1], shade[to + 2]), rule.from[0])); out[to] = r; out[to + 1] = g; out[to + 2] = b; }
  return out;
}

// ---- The outline. Its colour is kept in the points, one colour for each part of the cloth, so it has to follow the pictures. ----

/** Single texels of a picture, without opening all of it. */
function texels({levels: [{raw}], width, block}, spots) {
  const known = new Map(), out = new Uint8ClampedArray(spots.length * 4), across = Math.ceil(width / block);
  spots.forEach((spot, i) => { const x = spot % width, y = Math.floor(spot / width), cell = Math.floor(y / block) * across + Math.floor(x / block); let square = known.get(cell); if (!square) { square = new Uint8Array(block * block * 4); decodeBlock(raw.subarray(cell * 16, cell * 16 + 16), block, block, square); known.set(cell, square); }
    const at = (y % block * block + x % block) * 4; for (let k = 0; k < 4; k++) out[i * 4 + k] = square[at + k]; }); return out;
}
/** The parts of a mesh that touch and share an outline colour, and the texel in the middle of each triangle as it was made. */
function clothOf(mesh) {
  const {count, colors, uv, materials} = mesh, parts = mesh.whole ?? mesh.parts, positions = mesh.original ?? mesh.positions, up = Int32Array.from({length: count}, (_, i) => i), root = i => { while (up[i] !== i) i = up[i] = up[up[i]]; return i; }, spot = new Map(), line = Array.from({length: count}, (_, i) => [0, 1, 2].map(k => Math.round(colors[i * 4 + k] * 255)).join());
  for (let i = 0; i < count; i++) { const place = line[i] + "/" + [0, 1, 2].map(k => positions[i * 3 + k].toFixed(5)).join(), twin = spot.get(place); if (twin === undefined) spot.set(place, i); else up[root(i)] = root(twin); }
  for (const part of parts) for (let i = 0; i < part.length; i += 3) for (const k of [1, 2]) for (const from of k === 1 ? [0] : [0, 1]) if (line[part[i + from]] === line[part[i + k]]) up[root(part[i + from])] = root(part[i + k]);
  const at = (value, size) => Math.min(size - 1, Math.floor((value % 1 + 1) % 1 * size));
  const ranges = parts.map((part, r) => { const texture = materials[r]?.slots._BaseMap; if (!texture?.block) return null; const spots = new Uint32Array(part.length / 3), areas = new Float32Array(part.length / 3);
    spots.forEach((_, t) => { const [a, b, c] = part.subarray(t * 3, t * 3 + 3), e = [0, 1, 2].map(k => positions[b * 3 + k] - positions[a * 3 + k]), f = [0, 1, 2].map(k => positions[c * 3 + k] - positions[a * 3 + k]); areas[t] = Math.hypot(e[1] * f[2] - e[2] * f[1], e[2] * f[0] - e[0] * f[2], e[0] * f[1] - e[1] * f[0]) + 1e-12;
      spots[t] = at((uv[a * 2 + 1] + uv[b * 2 + 1] + uv[c * 2 + 1]) / 3, texture.height) * texture.width + at((uv[a * 2] + uv[b * 2] + uv[c * 2]) / 3, texture.width); }); return {part, texture, spots, areas, before: texels(texture, spots)}; }).filter(Boolean);
  return {ranges, owner: Int32Array.from({length: count}, (_, i) => root(i))};
}
/** An outline after its cloth went from one colour to another: turned like the cloth, and always darker than it. */
function follow(line, from, to) {
  const d = from[1] ** 2 + from[2] ** 2, dark = line[0] / Math.max(from[0], .05), L = to[0] * Math.min(.85, dark); if (d <= .06 ** 2) { const w = Math.min(1, Math.hypot(to[1], to[2]) / .1); return [L, line[1] * (1 - w) + to[1] * .8 * w, line[2] * (1 - w) + to[2] * .8 * w]; } // Pale cloth says nothing about a turn.
  let re = (to[1] * from[1] + to[2] * from[2]) / d, im = (to[2] * from[1] - to[1] * from[2]) / d; const size = Math.hypot(re, im); if (size > 2) { re *= 2 / size; im *= 2 / size; } return [L, line[1] * re - line[2] * im, line[1] * im + line[2] * re];
}
/** The colours of the points of ``mesh`` with the outline in step with new pictures and changes of colour (as ``paint`` takes them). */
export function outlines(mesh, {rules = [], images = {}} = {}) {
  if (!mesh.colors || !mesh.uv) return null; const {ranges, owner} = mesh.cloth ??= clothOf(mesh), sums = new Map(), out = mesh.colors.slice();
  for (const {part, texture, spots, areas, before} of ranges) { const image = images[texture.name], after = image ? new Uint8ClampedArray(before.length) : texels(texture, spots); if (image) spots.forEach((spot, i) => { for (let k = 0; k < 4; k++) after[i * 4 + k] = image[spot * 4 + k]; }); if (rules.length) recolor(after, after, rules);
    spots.forEach((_, t) => { const old = toLab(before[t * 4], before[t * 4 + 1], before[t * 4 + 2]), now = toLab(after[t * 4], after[t * 4 + 1], after[t * 4 + 2]), area = areas[t]; for (const id of new Set([owner[part[t * 3]], owner[part[t * 3 + 1]], owner[part[t * 3 + 2]]])) { let sum = sums.get(id); if (!sum) sums.set(id, sum = [0, 0, 0, 0, 0, 0, 0]); for (let k = 0; k < 3; k++) { sum[k] += old[k] * area; sum[k + 3] += now[k] * area; } sum[6] += area; } }); }
  const next = new Map(); for (const [id, sum] of sums) { const [from, to] = [0, 3].map(k => [0, 1, 2].map(i => sum[k + i] / sum[6])); if (Math.hypot(...from.map((v, k) => v - to[k])) > .02) next.set(id, linearOf(...follow(labOf(...out.subarray(id * 4, id * 4 + 3)), from, to)).map(v => Math.max(0, Math.min(1, v)))); }
  for (let i = 0; i < mesh.count; i++) next.get(owner[i])?.forEach((v, k) => { out[i * 4 + k] = v; }); return out;
}

const LEVEL = level => decodeImage(level.raw, level.width, level.height, level.block, level.block);
/** A picture half as large. */
export const smaller = (pixels, width, height) => { const w = Math.max(1, width >> 1), h = Math.max(1, height >> 1), out = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) for (let c = 0; c < 4; c++) { const at = (a, b) => pixels[(Math.min(b, height - 1) * width + Math.min(a, width - 1)) * 4 + c]; out[(y * w + x) * 4 + c] = (at(x * 2, y * 2) + at(x * 2 + 1, y * 2) + at(x * 2, y * 2 + 1) + at(x * 2 + 1, y * 2 + 1) + 2) >> 2; } return out; };

/** The colour pictures of a model: each with its shade picture. */
export const pictures = model => { const seen = new Set(), rows = []; for (const material of model.materials) { const base = material.slots._BaseMap, shade = material.slots._ShadeMap; if (base?.block && !seen.has(base)) { seen.add(base); rows.push({key: base.name.replace(/^t_chr_.*?-\d\d_/, ""), base, shade: shade?.block ? shade : null}); } } return rows.sort((a, b) => a.key < b.key ? -1 : 1); }; // By name: the order in the file differs.

/** Writes new pictures and colour changes into all sizes of the textures. ``images`` holds RGBA pictures by texture name, ``evened`` those without
 *  painted shade (even.js) by texture, as [before, after]. */
export function paint(model, {rules = [], images = {}, evened = new Map()}, progress = () => {}) {
  // The smaller sizes of a texture were drawn by the makers' tools: they take only the difference.
  const lift = texture => { let rows = evened.get(texture), at = 0; return pixels => { if (!rows) return pixels; const [was, now] = rows; for (let i = 0; i < pixels.length; i++) if (now[i] !== was[i]) pixels[i] += now[i] - was[i]; const w = Math.max(1, texture.width >> at), h = Math.max(1, texture.height >> at); rows = rows.map(row => smaller(row, w, h)); at++; return pixels; }; };
  const rows = pictures(model), jobs = rows.reduce((sum, row) => sum + row.base.levels.length + (row.shade?.levels.length ?? 0), 0); let done = 0;
  for (const {base, shade} of rows) { let image = images[base.name], shadeImage = shade && images[shade.name];
    const own = shade && shade.width === base.width && shade.height === base.height;
    const brighter = lift(base), brighterShade = shade && lift(shade); base.levels.forEach((level, i) => { const block = base.block, before = LEVEL({...level, block}), after = brighter(image ? Uint8ClampedArray.from(image) : before.slice()); let base0 = after;
      if (rules.length) { base0 = after.slice(); recolor(after, after, rules); }
      if (own && shade.levels[i]) { const target = shade.levels[i], old = LEVEL({...target, block: shade.block}), now = brighterShade(shadeImage ? Uint8ClampedArray.from(shadeImage) : old.slice()); if (rules.length) recolor(now, base0, rules); encodeChanges(target.raw, old, now, target.width, target.height, shade.block, shade.block); if (shadeImage) shadeImage = smaller(shadeImage, target.width, target.height); progress(++done / jobs); }
      encodeChanges(level.raw, before, after, level.width, level.height, block, block); if (image) image = smaller(image, level.width, level.height); progress(++done / jobs); });
    if (shade && !own) shade.levels.forEach(level => { const old = LEVEL({...level, block: shade.block}), now = brighterShade(shadeImage ? Uint8ClampedArray.from(shadeImage) : old.slice()); if (rules.length) recolor(now, now, rules); encodeChanges(level.raw, old, now, level.width, level.height, shade.block, shade.block); if (shadeImage) shadeImage = smaller(shadeImage, level.width, level.height); progress(++done / jobs); }); }
  const drawn = new Set(rows.flatMap(({base, shade}) => [base, shade])); for (const texture of evened.keys()) if (!drawn.has(texture)) { const more = lift(texture); for (const level of texture.levels) { const before = LEVEL({...level, block: texture.block}); encodeChanges(level.raw, before, more(before.slice()), level.width, level.height, texture.block, texture.block); } }
}

/** Whether two outfits are the same cut, so that the pictures of one fit the other. */
export function sameCut(a, b) {
  const x = pictures(a), y = pictures(b), u = a.meshes[0].uv, v = b.meshes[0].uv; if (x.length !== y.length || !u || !v) return false;
  // The bodies differ in a few points, so the places on the picture are compared, not the points themselves.
  const cells = 400, known = new Set(), cell = (p, q) => p * 4096 + q; for (let i = 0; i < v.length; i += 2) { const p = Math.floor(v[i] * cells), q = Math.floor(v[i + 1] * cells); for (let k = 0; k < 9; k++) known.add(cell(p - 1 + k % 3, q - 1 + (k / 3 | 0))); }
  let found = 0; for (let i = 0; i < u.length; i += 2) if (known.has(cell(Math.floor(u[i] * cells), Math.floor(u[i + 1] * cells)))) found++; if (found < u.length / 2 * 0.97) return false;
  return x.every((row, i) => row.key === y[i].key && ["base", "shade"].every(key => row[key]?.raw.length === y[i][key]?.raw.length && row[key]?.width === y[i][key]?.width && row[key]?.block === y[i][key]?.block));
}
export const takePictures = (model, other) => { for (const mesh of model.meshes) outlines(mesh); return pictures(model).forEach((row, i) => { const from = pictures(other)[i]; row.base.raw.set(from.base.raw); row.shade?.raw.set(from.shade.raw); }); }; // The outline needs the colours from before.

/** All edits of a recipe on a freshly opened model. */
const SIDES = ["axisX", "axisY", "axisZ"];
/** The numbers of a swaying part after a change, each from -1 (less) to 1 (more). The game adds up, sixty times a second:
 *  ``spring`` of the last speed, a pull home that ``damping`` weakens, ``stiffness`` along the part, and ``mass`` downwards. */
function swayed(value, {soft = 0, range = 0, spring = 0, mass = 0, ball = 0}) {
  const by = 4 ** soft, wide = 2 ** range, end = old => Math.max(-180, Math.min(180, Math.round(old * wide))), towards = (old, most, share) => share > 0 ? old + Math.max(0, most - old) * share : share < 0 ? old * (1 + share) : old;
  return {damping: by === 1 ? value.damping : Math.min(1, value.damping / by), stiffness: by === 1 ? value.stiffness : Math.min(1, value.stiffness / by), ..."spring" in value && {spring: towards(value.spring, 1.4, spring)}, ..."mass" in value && {mass: towards(value.mass, value.mass + 5, mass)},
    ...value.dynamicCollider && {dynamicCollider: {...value.dynamicCollider, float_A: Math.min(Math.max(.1, value.dynamicCollider.float_A), value.dynamicCollider.float_A * 4 ** ball)}},
    limitInfo: wide === 1 ? value.limitInfo : {...value.limitInfo, ...Object.fromEntries(SIDES.map(axis => [axis, {x: end(value.limitInfo[axis].x), y: end(value.limitInfo[axis].y)}]))}};
}

/** The swing of the same flesh on another outfit: the breast of its body, or the bone of the same name. */
function feelOf(other, row) {
  const match = other.scripts.find(item => item.kind === row.kind && item.value.m_Enabled && (row.kind === "ActorSwingBreastBone" || item.bone === row.bone)); if (!match) return null; const v = match.value, out = {};
  for (const key of ["damping", "stiffness", "spring", "mass", "average"]) if (typeof row.value[key] === "number" && typeof v[key] === "number") out[key] = v[key];
  out.limitInfo = {...row.value.limitInfo, useLimit: v.limitInfo.useLimit, ...Object.fromEntries(SIDES.map(axis => [axis, {...row.value.limitInfo[axis], x: v.limitInfo[axis].x, y: v.limitInfo[axis].y}]))}; return out;
}
/** The numbers of a script of ``others`` after a change, see TUNE. The game pulls flesh home the more, the less its ``damping`` is. */
function tunedOf(value, {kind, sum: {soft = 0, spring = 0, range = 0, ball = 0}, from}) {
  const scaled = (c, by) => ({...c, float_A: c.float_A * by, float_B: c.float_B * by});
  if (FLESH.has(kind)) { const out = {...value, ...from}; if (soft <= -1) return {...out, m_Enabled: 0}; if (soft) { out.damping *= 1 + soft; out.stiffness = Math.min(1, out.stiffness * 4 ** -soft); } if (spring && typeof out.spring === "number") out.spring *= 1 + spring;
    if (range && out.limitInfo.useLimit) out.limitInfo = {...out.limitInfo, ...Object.fromEntries(SIDES.map(axis => [axis, {...out.limitInfo[axis], x: out.limitInfo[axis].x * (1 + range), y: out.limitInfo[axis].y * (1 + range)}]))};
    for (const c of ["dynamicCollider", "breastCollider"]) if (ball && out[c]) out[c] = scaled(out[c], 2 ** ball); return out; }
  if (kind === "collider") return ball ? {...value, staticCollider: scaled(value.staticCollider, 2 ** ball)} : value;
  if (kind === "link") { const by = ball < 0 ? 1 + ball : 4 ** ball; return {...value, chains: {...value.chains, layers: value.chains.layers.map(layer => ({...layer, radius: layer.radius * by, active: by > 0 ? layer.active : 0}))}}; }
  if (kind === "furisode") return {...value, ...Object.fromEntries(Object.entries(value).filter(([key, v]) => key.startsWith("_connection") && typeof v?.coefficient === "number").map(([key, v]) => [key, {...v, coefficient: v.coefficient * 2 ** soft, min: Math.max(-180, v.min * 2 ** range), max: Math.min(180, v.max * 2 ** range)}]))};
  return value;
}
/** Writes into a script what ``next`` holds otherwise, number by number. */
function write(value, next, set) { for (const [key, v] of Object.entries(next)) { const old = value[key]; if (typeof old === "number") { if (typeof v === "number" && v !== old) set(value, key, v); } else if (old && typeof old === "object" && v && typeof v === "object" && v !== old) write(old, v, set); } }

/** Turns the directions that the light uses along with the surface where a mesh has another form than in its file. The game's own directions are
 *  not always those of the triangles, so each keeps its difference and turns by as much as the surface around it does. */
export function relight(mesh) {
  const {count, positions, original} = mesh; if (!mesh.facing?.[0] || !original || !positions.some((v, i) => v !== original[i])) return; const [normals, tangents] = mesh.facing, lists = mesh.whole ?? mesh.parts;
  if (!mesh.weld) { const known = new Map(); mesh.weld = Int32Array.from({length: count}, (_, i) => { const key = [...original.subarray(i * 3, i * 3 + 3), ...normals.subarray(i * 3, i * 3 + 3)].map(v => v.toFixed(4)).join(); if (!known.has(key)) known.set(key, i); return known.get(key); }); } // A seam of the picture is no edge of the cloth.
  const ways = points => { const sum = new Float64Array(count * 3); for (const list of lists) for (let t = 0; t < list.length; t += 3) { const [a, b, c] = [list[t] * 3, list[t + 1] * 3, list[t + 2] * 3], [x, y, z] = [points[b] - points[a], points[b + 1] - points[a + 1], points[b + 2] - points[a + 2]], [u, v, w] = [points[c] - points[a], points[c + 1] - points[a + 1], points[c + 2] - points[a + 2]], n = [y * w - z * v, z * u - x * w, x * v - y * u];
    for (const at of [a, b, c]) { const to = mesh.weld[at / 3] * 3; sum[to] += n[0]; sum[to + 1] += n[1]; sum[to + 2] += n[2]; } } return sum; };
  const before = mesh.ways ??= ways(original), after = ways(positions), outN = normals.slice(), outT = tangents?.slice();
  for (let i = 0; i < count; i++) { const at = mesh.weld[i] * 3, a = [before[at], before[at + 1], before[at + 2]], b = [after[at], after[at + 1], after[at + 2]], one = Math.hypot(...a), two = Math.hypot(...b); if (one < 1e-14 || two < 1e-14) continue;
    const p = a.map(v => v / one), q = b.map(v => v / two), c = p[0] * q[0] + p[1] * q[1] + p[2] * q[2]; if (c > 1 - 1e-9 || c < -.5) continue; const k = [p[1] * q[2] - p[2] * q[1], p[2] * q[0] - p[0] * q[2], p[0] * q[1] - p[1] * q[0]];
    const turned = v => { const cross = [k[1] * v[2] - k[2] * v[1], k[2] * v[0] - k[0] * v[2], k[0] * v[1] - k[1] * v[0]], along = (k[0] * v[0] + k[1] * v[1] + k[2] * v[2]) / (1 + c); return [0, 1, 2].map(r => v[r] * c + cross[r] + k[r] * along); };
    outN.set(turned(normals.subarray(i * 3, i * 3 + 3)), i * 3); if (outT) outT.set(turned(tangents.subarray(i * 4, i * 4 + 3)), i * 4); }
  mesh.normals = outN; mesh.tangents = outT ?? tangents;
}

/** Whose body an outfit has before its measures change: the wearer's, or that of its owner when the two could not be compared. */
export const ownerOf = ({asset, donor}, body) => donor && !body ? donor : asset;
export function shape(model, recipe, wearer, body) {
  model.reset(); sculpted(model, recipe); if (recipe.donor && wearer) { model.fit(wearer); if (body) model.follow(body); }
  const seated = recipe.seat && recipe.kind === "body" && [...Object.values(recipe.measure ?? {}), ...Object.keys(swaysOf(recipe))].some(Boolean) ? model.seated ??= seats(model) : null; // Where the ornaments lie before anything changes its size.
  const {measure = {}} = recipe, asset = ownerOf(recipe, body); if (recipe.kind === "body") grow(model, {...Object.fromEntries(["chest", "waist", "hip", "thigh"].map(key => [key, held(key, measure[key])])), chestLeft: measure.chestLeft, chestRight: measure.chestRight, chestRibs: measure.chestRibs, chestFit: measure.chestFit}, asset, recipe.donor ?? recipe.asset);
  const sways = swaysOf(recipe); model.hang(sways); if (recipe.kind === "body") model.measure(recipe.measure ?? {}); model.tuned = sways; if (seated) reseat(model, seated); widen(model, recipe.room); model.meshes.forEach(relight);
}
