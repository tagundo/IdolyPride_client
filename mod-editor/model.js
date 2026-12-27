// SPDX-License-Identifier: AGPL-3.0-or-later
// A character file as bones, meshes and textures, and the edits on it.
//
// Every edit starts from the untouched original and writes numbers back into the same places of the file.
// A recipe describes all edits of a mod, so that the preview and the saved file always come from the same rules.
import {AT} from "./bundle.js";
import {decodeImage, encodeChanges} from "./astc.js";

const ASTC = {48: 4, 49: 5, 50: 6, 51: 8, 66: 4, 67: 5, 68: 6, 69: 8}; // Unity's texture formats and the block size.
const fail = code => { throw new Error(code); };
export const LIMIT = 0.15; // Measures are for fitting: a part changes by 15 % at most.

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
const SIZES = {0: 4, 1: 2, 2: 1, 3: 1, 4: 2, 5: 2, 6: 1, 7: 1, 8: 2, 9: 2, 10: 4, 11: 4};
const number = (view, at, format) => format === 0 ? view.getFloat32(at, true) : format === 1 ? half(view, at) : format === 2 ? view.getUint8(at) / 255 : format === 3 ? view.getInt8(at) / 127
  : format === 4 ? view.getUint16(at, true) / 65535 : format === 5 ? view.getInt16(at, true) / 32767 : format === 6 ? view.getUint8(at) : format === 7 ? view.getInt8(at)
  : format === 8 ? view.getUint16(at, true) : format === 9 ? view.getInt16(at, true) : format === 10 ? view.getUint32(at, true) : view.getInt32(at, true);

function readMesh(assets, object) {
  const mesh = assets.read(object), data = mesh.m_VertexData, count = data.m_VertexCount, raw = data.m_DataSize;
  if (!count || !raw.length || raw.length < count * 12) fail("model_mesh_unsupported");
  const view = new DataView(raw.buffer, raw.byteOffset, raw.length), channels = data.m_Channels, strides = [0, 0, 0, 0], starts = [0, 0, 0, 0];
  for (const c of channels) if (c.dimension) strides[c.stream] += SIZES[c.format] * (c.dimension & 15);
  for (let s = 1; s < 4; s++) { const end = starts[s - 1] + strides[s - 1] * count; starts[s] = end + (-end & 15); }
  const channel = (index, width) => { const c = channels[index]; if (!c || !c.dimension) return null; const size = c.dimension & 15, out = new Float32Array(count * width);
    for (let i = 0; i < count; i++) for (let k = 0; k < Math.min(size, width); k++) out[i * width + k] = number(view, starts[c.stream] + i * strides[c.stream] + c.offset + k * SIZES[c.format], c.format); return out; };
  if (channels[0].format !== 0) fail("model_mesh_unsupported");
  const wide = mesh.m_IndexFormat === 1, index = mesh.m_IndexBuffer, indexView = new DataView(index.buffer, index.byteOffset, index.length);
  const joints = channel(13, 4); let weights = channel(12, 4); if (joints && !weights) { weights = new Float32Array(count * 4); for (let i = 0; i < count; i++) weights[i * 4] = 1; }
  return {name: mesh.m_Name, count, positions: channel(0, 3), normals: channel(1, 3), tangents: channel(2, 4), colors: channel(3, 4), uv: channel(4, 2), uv1: channel(5, 2), weights, joints, blends: mesh.m_Shapes.channels.length, shapes: mesh.m_Shapes,
    bindRows: mesh.m_BindPose, bind: mesh.m_BindPose.map(m => [m.e00, m.e10, m.e20, m.e30, m.e01, m.e11, m.e21, m.e31, m.e02, m.e12, m.e22, m.e32, m.e03, m.e13, m.e23, m.e33]),
    parts: mesh.m_SubMeshes.map(part => { const step = wide ? 4 : 2, out = new Uint32Array(part.indexCount); for (let i = 0; i < part.indexCount; i++) out[i] = part.baseVertex + (wide ? indexView.getUint32(part.firstByte + i * 4, true) : indexView.getUint16(part.firstByte + i * 2, true)); return out; }),
    write: positions => { for (let i = 0; i < count; i++) for (let k = 0; k < 3; k++) view.setFloat32(starts[0] + i * strides[0] + channels[0].offset + k * 4, positions[i * 3 + k], true); }};
}

export class Model {
  constructor(bundle) {
    this.bundle = bundle; const assets = this.assets = bundle.assets[0], of = type => assets.objects.filter(object => object.type === type);
    const names = new Map(of("GameObject").map(object => [object.id, assets.read(object).m_Name])), scripts = new Map(of("MonoScript").map(object => [object.id, assets.read(object).m_ClassName]));
    this.bones = new Map(of("Transform").map(object => { const node = assets.read(object); return [object.id, {id: object.id, name: names.get(node.m_GameObject.m_PathID), parent: node.m_Father.m_PathID, node,
      p: {...node.m_LocalPosition}, q: {...node.m_LocalRotation}, s: {...node.m_LocalScale}}]; }));
    this.byName = new Map([...this.bones.values()].map(bone => [bone.name, bone])); this.owner = names;
    this.scripts = of("MonoBehaviour").map(object => [object.id, assets.read(object)]).map(([id, value]) => ({id, kind: scripts.get(value.m_Script.m_PathID), bone: names.get(value.m_GameObject.m_PathID), value})); this.owners = new Map(this.scripts.map(row => [row.id, row.bone]));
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

  reset() { for (const bone of this.bones.values()) { bone.p = {...bone.node.m_LocalPosition}; bone.q = {...bone.node.m_LocalRotation}; bone.s = {...bone.node.m_LocalScale}; } for (const mesh of this.meshes) { mesh.positions = (mesh.original ??= mesh.positions).slice(); mesh.bind = (mesh.originalBind ??= mesh.bind).map(matrix => matrix.slice()); } }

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

  /** ``values`` holds a share (-0.15 to 0.15) for each of MEASURES. */
  measure(values) {
    const share = key => Math.max(-LIMIT, Math.min(LIMIT, Number(values[key]) || 0));
    const mesh = this.meshes[0], names = mesh.bones.map(id => this.bones.get(id)?.name ?? ""), world = this.#bindWorld(mesh), change = new Float32Array(mesh.positions.length); let changed = false;
    for (const [key, row] of Object.entries(MEASURES)) { const by = share(key); if (!by || !row.around) continue; changed = true;
      const members = names.map(name => row.around.test(name)), centre = row.bone ? world.get(row.bone) : null; if (row.bone && !centre) continue;
      for (let i = 0; i < mesh.count; i++) for (let k = i * 4; k < i * 4 + 4; k++) { const part = mesh.weights[k], joint = mesh.joints[k]; if (!part || !members[joint]) continue;
        const m = centre ?? world.get(names[joint]), axis = row.bone ? [0, 1, 0] : [m[0], m[1], m[2]], d = [0, 1, 2].map(r => mesh.positions[i * 3 + r] - m[12 + r]), along = d[0] * axis[0] + d[1] * axis[1] + d[2] * axis[2];
        for (let r = 0; r < 3; r++) change[i * 3 + r] += part * by * (d[r] - along * axis[r]); } }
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
  swings() {
    const groups = new Map(); for (const row of this.scripts) if (row.kind === "ActorSwingDynamicBone" && !OWN.test(row.bone)) { const key = swingKind(row.bone); if (!groups.has(key)) groups.set(key, []); groups.get(key).push(row); } return groups;
  }

  /** Longer or shorter hanging parts: the chains of bones and the cloth between them. ``values``: kind to factor. */
  lengthen(values) {
    const kinds = new Map(); for (const [kind, rows] of this.swings()) { const by = Number(values[kind]) || 1; if (by !== 1) for (const row of rows) kinds.set(row.bone, Math.max(0.5, Math.min(1.5, by))); }
    if (!kinds.size) return;
    for (const bone of this.bones.values()) { const parent = this.bones.get(bone.parent), by = parent && kinds.get(parent.name); if (by && kinds.has(bone.name)) for (const axis of ["x", "y", "z"]) bone.p[axis] *= by; }
    for (const mesh of this.meshes) { if (!mesh.weights) continue; const world = this.#bindWorld(mesh), names = mesh.bones.map(id => this.bones.get(id)?.name ?? "");
      const next = mesh.positions.slice(); for (let i = 0; i < mesh.count; i++) for (let k = i * 4; k < i * 4 + 4; k++) { const part = mesh.weights[k], name = names[mesh.joints[k]], by = part && kinds.get(name); if (!by) continue;
        const m = world.get(name), along = [0, 1, 2].reduce((sum, r) => sum + (mesh.positions[i * 3 + r] - m[12 + r]) * m[r], 0) * (by - 1); for (let r = 0; r < 3; r++) next[i * 3 + r] += part * along * m[r]; }
      mesh.positions = next; }
  }

  /** ``values``: kind to {soft, range}, both from -1 (calmer) to 1 (livelier). */
  swing(values) {
    const set = (owner, key, value) => { if (owner[key] !== value) this.assets.set(owner, key, value); };
    for (const [kind, rows] of this.swings()) if (values[kind]) for (const {value} of rows) { const next = softer(value, values[kind]); set(value, "damping", next.damping); set(value, "stiffness", next.stiffness); for (const axis of SIDES) for (const end of ["x", "y"]) set(value.limitInfo[axis], end, next.limitInfo[axis][end]); }
  }

  /** The numbers of a swinging part with the change that the page shows now; the file keeps its own until ``swing``. */
  swayOf({bone, value}) { const change = !OWN.test(bone) && this.tuned?.[swingKind(bone)]; return change ? {...value, ...softer(value, change)} : value; }

  commit() {
    let changed = false; for (const bone of this.bones.values()) for (const [key, now] of [["m_LocalPosition", bone.p], ["m_LocalRotation", bone.q], ["m_LocalScale", bone.s]]) for (const axis of Object.keys(now)) if (bone.node[key][axis] !== now[axis]) { this.assets.set(bone.node[key], axis, now[axis]); changed = true; }
    for (const mesh of this.meshes) { if (mesh.original && mesh.positions.some((v, i) => v !== mesh.original[i])) { mesh.write(mesh.positions); changed = true; }
      if (this.wearer) mesh.bind.forEach((matrix, i) => ["e03", "e13", "e23"].forEach((key, r) => this.assets.set(mesh.bindRows[i], key, matrix[12 + r])));
      const box = mesh.renderer.m_AABB; if (changed) for (const axis of ["x", "y", "z"]) this.assets.set(box.m_Extent, axis, box.m_Extent[axis] * 1.2); } // A larger box: the game hides what is outside the picture.
    if (this.wearer) for (const row of this.scripts) if (row.kind === "ActorSwingStaticBone") { // The cloth must keep off the body of the wearer.
      const other = this.wearer.scripts.find(item => item.kind === row.kind && item.bone === row.bone); if (!other) continue; const to = row.value.staticCollider, from = other.value.staticCollider;
      for (const point of ["vector3_A", "vector3_B"]) for (const axis of ["x", "y", "z"]) this.assets.set(to[point], axis, from[point][axis]); this.assets.set(to, "float_A", from.float_A); this.assets.set(to, "float_B", from.float_B); }
  }

  /** The names under which the game looks for the file; the mod of another outfit takes the wearer's. */
  rename(name, cab) {
    const object = this.assets.objects.find(row => row.type === "AssetBundle"), value = this.assets.read(object); if (value.m_Container.length !== 1) fail("model_container_unsupported");
    this.assets.setTexts(object, [[value, "m_Name", name], [value.m_Container[0], "first", name], [value, "m_AssetBundleName", name]]); if (cab) this.bundle.setCab(cab);
  }
}

// The bones of the body itself. All characters have them; every other bone belongs to the outfit.
export const BODY = /^(Reference|Move|LookAt|Hips|Pelvis|Spine\d?|Neck|Head|IK.*|.*_DIS|(Left|Right)(Shoulder|Arm|ForeArm|Hand|Hand\d?_?[EIH]?|Hand(Thumb|Index|Middle|Ring|Pinky)\d|UpLeg|Leg|Foot|ToeBase|Bust\d.*|Hip\d.*)(_[HEI])?)$/;

export const MEASURES = {
  chest: {around: /^(Spine2|(Left|Right)Bust\d.*)$/, bone: "Spine2"}, waist: {around: /^(Spine|Spine1)$/, bone: "Spine"}, hip: {around: /^(Hips|Pelvis|(Left|Right)Hip\d.*|.*Skirt.*)$/, bone: "Pelvis"},
  shoulder: {along: /^(Left|Right)Arm$/}, upperArm: {around: /^(Left|Right)Arm(_H)?$/}, lowerArm: {around: /^(Left|Right)ForeArm(_H)?$/}, thigh: {around: /^(Left|Right)UpLeg$/}, calf: {around: /^(Left|Right)Leg(_H)?$/},
  torso: {along: /^(Spine\d?|Neck)$/}, arm: {along: /^(Left|Right)(ForeArm|Hand)$/}, leg: {along: /^(Left|Right)(Leg|Foot)$/},
};

const KINDS = [["skirt", /Skirt/i], ["ribbon", /Bow|Ribbon|Lace/i], ["hair", /Hair|Bang|Pony|Braid|Twin/i], ["sleeve", /Sleeve|Cuff|Furisode/i], ["coat", /Coat|Jacket|Cape|Mant|Cloak|Haori|Hood/i], ["shirt", /Shirt|Blouse|Hem|Frill/i], ["tie", /Tie|Scarf|Muffler/i], ["tail", /Tail/i], ["ear", /Ear/i]];
const OWN = /Bust|Breast|^(Left|Right)Hip\d/; // Parts of the body, not of the outfit.
export const swingKind = bone => KINDS.find(([, test]) => test.test(bone))?.[0] ?? "other";

// ---- Colours. The same rule runs here for the file and in the shader for the preview. ----

const LINEAR = Float32Array.from({length: 256}, (_, v) => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
const STEPS = 4096, GAMMA = Uint8Array.from({length: STEPS + 1}, (_, i) => { const v = i / STEPS; return Math.round(255 * (v <= 0.0031308 ? v * 12.92 : 1.055 * v ** (1 / 2.4) - 0.055)); });
export function toLab(r, g, b) {
  r = LINEAR[r]; g = LINEAR[g]; b = LINEAR[b];
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b), m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b), s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s, 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s, 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s];
}
const byte = v => GAMMA[v <= 0 ? 0 : v >= 1 ? STEPS : Math.round(v * STEPS)];
export function toRgb(L, a, b) {
  const l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3, m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3, s = (L - 0.0894841775 * a - 1.291485548 * b) ** 3;
  return [byte(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s), byte(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s), byte(-0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s)];
}
const smooth = (a, b, v) => { v = Math.max(0, Math.min(1, (v - a) / (b - a))); return v * v * (3 - 2 * v); };

// Skin, from pale to flushed, as a line between two colours. A change of cloth leaves it alone, unless skin was chosen.
const SKIN = [[253, 230, 221], [236, 150, 130]].map(color => toLab(...color)), LINE = [SKIN[1][1] - SKIN[0][1], SKIN[1][2] - SKIN[0][2]];
const skinDistance = (a, b) => { const x = a - SKIN[0][1], y = b - SKIN[0][2], at = Math.max(0, Math.min(1, (x * LINE[0] + y * LINE[1]) / (LINE[0] ** 2 + LINE[1] ** 2))); return Math.hypot(x - at * LINE[0], y - at * LINE[1]); };
const notSkin = lab => Math.max(smooth(0.012, 0.03, skinDistance(lab[1], lab[2])), 1 - smooth(0.55, 0.68, lab[0]));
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

const LEVEL = level => decodeImage(level.raw, level.width, level.height, level.block, level.block);
const smaller = (pixels, width, height) => { const w = Math.max(1, width >> 1), h = Math.max(1, height >> 1), out = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) for (let c = 0; c < 4; c++) { const at = (a, b) => pixels[(Math.min(b, height - 1) * width + Math.min(a, width - 1)) * 4 + c]; out[(y * w + x) * 4 + c] = (at(x * 2, y * 2) + at(x * 2 + 1, y * 2) + at(x * 2, y * 2 + 1) + at(x * 2 + 1, y * 2 + 1) + 2) >> 2; } return out; };

/** The colour pictures of a model: each with its shade picture. */
export const pictures = model => { const seen = new Set(), rows = []; for (const material of model.materials) { const base = material.slots._BaseMap, shade = material.slots._ShadeMap; if (base?.block && !seen.has(base)) { seen.add(base); rows.push({key: base.name.replace(/^t_chr_.*?-\d\d_/, ""), base, shade: shade?.block ? shade : null}); } } return rows.sort((a, b) => a.key < b.key ? -1 : 1); }; // By name: the order in the file differs.

/** Writes new pictures and colour changes into all sizes of the textures. ``images`` holds RGBA pictures by texture name. */
export function paint(model, {rules = [], images = {}}, progress = () => {}) {
  const rows = pictures(model), jobs = rows.reduce((sum, row) => sum + row.base.levels.length + (row.shade?.levels.length ?? 0), 0); let done = 0;
  for (const {base, shade} of rows) { let image = images[base.name], shadeImage = shade && images[shade.name];
    const own = shade && shade.width === base.width && shade.height === base.height;
    base.levels.forEach((level, i) => { const block = base.block, before = LEVEL({...level, block}), after = image ? Uint8ClampedArray.from(image) : before.slice(); let base0 = after;
      if (rules.length) { base0 = after.slice(); recolor(after, after, rules); }
      if (own && shade.levels[i]) { const target = shade.levels[i], old = LEVEL({...target, block: shade.block}), now = shadeImage ? Uint8ClampedArray.from(shadeImage) : old.slice(); if (rules.length) recolor(now, base0, rules); encodeChanges(target.raw, old, now, target.width, target.height, shade.block, shade.block); if (shadeImage) shadeImage = smaller(shadeImage, target.width, target.height); progress(++done / jobs); }
      encodeChanges(level.raw, before, after, level.width, level.height, block, block); if (image) image = smaller(image, level.width, level.height); progress(++done / jobs); });
    if (shade && !own) shade.levels.forEach(level => { const old = LEVEL({...level, block: shade.block}), now = shadeImage ? Uint8ClampedArray.from(shadeImage) : old.slice(); if (rules.length) recolor(now, now, rules); encodeChanges(level.raw, old, now, level.width, level.height, shade.block, shade.block); if (shadeImage) shadeImage = smaller(shadeImage, level.width, level.height); progress(++done / jobs); }); }
}

/** Whether two outfits are the same cut, so that the pictures of one fit the other. */
export function sameCut(a, b) {
  const x = pictures(a), y = pictures(b), u = a.meshes[0].uv, v = b.meshes[0].uv; if (x.length !== y.length || !u || !v) return false;
  // The bodies differ in a few points, so the places on the picture are compared, not the points themselves.
  const cells = 400, known = new Set(), cell = (p, q) => p * 4096 + q; for (let i = 0; i < v.length; i += 2) { const p = Math.floor(v[i] * cells), q = Math.floor(v[i + 1] * cells); for (let k = 0; k < 9; k++) known.add(cell(p - 1 + k % 3, q - 1 + (k / 3 | 0))); }
  let found = 0; for (let i = 0; i < u.length; i += 2) if (known.has(cell(Math.floor(u[i] * cells), Math.floor(u[i + 1] * cells)))) found++; if (found < u.length / 2 * 0.97) return false;
  return x.every((row, i) => row.key === y[i].key && ["base", "shade"].every(key => row[key]?.raw.length === y[i][key]?.raw.length && row[key]?.width === y[i][key]?.width && row[key]?.block === y[i][key]?.block));
}
export const takePictures = (model, other) => pictures(model).forEach((row, i) => { const from = pictures(other)[i]; row.base.raw.set(from.base.raw); row.shade?.raw.set(from.shade.raw); });

/** All edits of a recipe on a freshly opened model. */
const SIDES = ["axisX", "axisY", "axisZ"];
/** Swaying numbers of a part after a change: ``soft`` and ``range`` from -1 to 1. */
function softer(value, {soft, range}) {
  const limit = v => Math.max(-1, Math.min(1, Number(v) || 0)), by = 4 ** limit(soft), wide = 2 ** limit(range), end = old => Math.max(-180, Math.min(180, Math.round(old * wide)));
  return {damping: by === 1 ? value.damping : Math.min(1, value.damping / by), stiffness: by === 1 ? value.stiffness : Math.min(1, value.stiffness / by),
    limitInfo: wide === 1 ? value.limitInfo : {...value.limitInfo, ...Object.fromEntries(SIDES.map(axis => [axis, {x: end(value.limitInfo[axis].x), y: end(value.limitInfo[axis].y)}]))}};
}

export function shape(model, recipe, wearer, body) {
  model.reset(); if (recipe.donor && wearer) { model.fit(wearer); if (body) model.follow(body); }
  model.lengthen(recipe.length ?? {}); if (recipe.kind === "body") model.measure(recipe.measure ?? {}); model.tuned = recipe.swing;
}
