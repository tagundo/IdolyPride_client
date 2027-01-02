// SPDX-License-Identifier: AGPL-3.0-or-later
// A part of one outfit on another. The triangles bring along what they need: their material with its pictures, the bones of the outfit that they
// hang on, and the components that let those bones swing. Everything else of the file stays as it is, and the new triangles follow the old ones.
import {fromText, sizeOf} from "./cut.js";
import {standing} from "./body.js";
import {MOST, crc32, fail, turnBack} from "./exchange.js";
import {BODY, Model, SCRIPTS, compose, halfOf, multiply, relight} from "./model.js";
import {Bundle} from "./bundle.js";

const UNIT = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], STRIDES = [40, 8, 32], CLASS = {GameObject: 1, Transform: 4, Material: 21, Texture2D: 28, MonoScript: 115};
const EMPTY = [0xfc, 0xfd, 255, 255, 255, 255, 255, 255, 0, 0, 0, 0, 0, 0, 255, 255]; // A block of one black colour.
/** What can be set on a part: how far it goes in metres, its size as a share, and its turns in degrees. */
export const PLACE = {x: [-.4, .4], y: [-.6, .6], z: [-.4, .4], size: [-.7, 1.5], turn: [-180, 180], tilt: [-180, 180], lean: [-180, 180]};
export const placeOf = (place = {}) => Object.fromEntries(Object.entries(PLACE).map(([key, [low, high]]) => [key, Math.min(high, Math.max(low, Number(place[key]) || 0))]));

/** Bones that every body or every head of hair has. All others belong to the outfit. */
const fixed = name => BODY.test(name) || /^Head(_Hair|\d_[EI])$/.test(name);
const link = id => ({m_FileID: 0, m_PathID: id}), NONE = link(0n);
/** Turns, sizes and moves around ``centre``, as a matrix. */
function placing(place, centre) {
  const {x, y, z, size, turn, tilt, lean} = placeOf(place), scale = 1 + size, [a, b, c] = [tilt, turn, lean].map(v => v * Math.PI / 360), round = (axis, half) => { const q = {x: 0, y: 0, z: 0, w: Math.cos(half)}; q[axis] = Math.sin(half); return compose({x: 0, y: 0, z: 0}, q, {x: 1, y: 1, z: 1}); };
  const m = multiply(round("y", b), multiply(round("x", a), round("z", c))).map((v, i) => i < 12 && i % 4 < 3 ? v * scale : v), to = [0, 1, 2].map(r => centre[r] + [x, y, z][r] - (m[r] * centre[0] + m[4 + r] * centre[1] + m[8 + r] * centre[2])); return [...m.slice(0, 12), ...to, 1];
}
/** The place, turn and size of a matrix. */
function partsOf(m) {
  const s = [0, 4, 8].map(at => Math.hypot(m[at], m[at + 1], m[at + 2]) || 1), [a, b, c, d, e, f, g, h, k] = [0, 1, 2, 4, 5, 6, 8, 9, 10].map((at, i) => m[at] / s[Math.floor(i / 3)]), q = {x: 0, y: 0, z: 0, w: 1}, sum = a + e + k;
  if (sum > 0) { const r = Math.sqrt(sum + 1) * 2; Object.assign(q, {w: r / 4, x: (f - h) / r, y: (g - c) / r, z: (b - d) / r}); } else if (a > e && a > k) { const r = Math.sqrt(1 + a - e - k) * 2; Object.assign(q, {w: (f - h) / r, x: r / 4, y: (d + b) / r, z: (g + c) / r}); }
  else if (e > k) { const r = Math.sqrt(1 + e - a - k) * 2; Object.assign(q, {w: (g - c) / r, x: (d + b) / r, y: r / 4, z: (h + f) / r}); } else { const r = Math.sqrt(1 + k - a - e) * 2; Object.assign(q, {w: (b - d) / r, x: (g + c) / r, y: (h + f) / r, z: r / 4}); }
  return {p: {x: m[12], y: m[13], z: m[14]}, q, s: {x: s[0], y: s[1], z: s[2]}};
}
/** Blocks of a picture that the triangles do not reach become empty: they pack to nothing. */
function thinned({levels, block, raw}, uv, triangles) {
  const out = raw.slice(); if (triangles.some(i => uv[i * 2] < 0 || uv[i * 2] > 1 || uv[i * 2 + 1] < 0 || uv[i * 2 + 1] > 1)) return out; // This picture repeats.
  for (const {width, height, raw: level} of levels) { const cols = Math.ceil(width / block), rows = Math.ceil(height / block), used = new Uint8Array(cols * rows), at = level.byteOffset - raw.byteOffset;
    for (let i = 0; i < triangles.length; i += 3) { const u = [0, 1, 2].map(k => uv[triangles[i + k] * 2] * width / block), v = [0, 1, 2].map(k => uv[triangles[i + k] * 2 + 1] * height / block), left = Math.max(0, Math.floor(Math.min(...u) - 1)), right = Math.min(cols - 1, Math.floor(Math.max(...u) + 1)); for (let row = Math.max(0, Math.floor(Math.min(...v) - 1)); row <= Math.min(rows - 1, Math.floor(Math.max(...v) + 1)); row++) used.fill(1, row * cols + left, row * cols + right + 1); }
    for (let n = 0; n < used.length; n++) if (!used[n]) out.set(EMPTY, at + n * 16); }
  return out;
}

/** The mesh that takes the new points: the outfit, or the hair itself. Small ornaments have a simpler layout. */
export const mainOf = model => model.meshes.filter(mesh => mesh.mixed).sort((a, b) => b.count - a.count)[0] ?? fail("model_mesh_unsupported");
/** All meshes of a file as one, in their order, together with where the points stand. */
function joined(model) {
  const stands = model.meshes.map(mesh => standing(model, mesh)), all = key => { const lists = model.meshes.map((mesh, i) => key(mesh, stands[i], i)); if (lists.some(list => !list)) return null; const out = new Float32Array(lists.reduce((sum, list) => sum + list.length, 0)); let at = 0; for (const list of lists) { out.set(list, at); at += list.length; } return out; };
  let bones = 0, points = 0; const firsts = model.meshes.map(mesh => { const row = [bones, points]; bones += mesh.bones.length; points += mesh.count; return row; });
  return {bones: model.meshes.flatMap(mesh => mesh.bones), parts: model.meshes.flatMap((mesh, i) => (mesh.whole ?? mesh.parts).map(part => part.map(v => v + firsts[i][1]))), materials: model.meshes.flatMap(mesh => mesh.materials), links: model.meshes.flatMap(mesh => mesh.renderer.m_Materials),
    weights: all(mesh => mesh.weights), joints: all((mesh, _, i) => mesh.joints?.map(j => j + firsts[i][0])), normals: all(mesh => mesh.normals), tangents: all(mesh => mesh.tangents), colors: all(mesh => mesh.colors), uv: all(mesh => mesh.uv), stand: {points: all((_, stand) => stand.points), turns: all((_, stand) => stand.turns)}};
}

/** What does not depend on where a part goes: the chosen triangles of ``from``, its points on the body of ``to``, and the bones to bring.
 *  Both models are reset. ``faces``: the text of a set (cut.js) over all meshes of the file; ``body``: the difference of the two bodies (body.js). */
export function prepare(to, from, {faces, body}) {
  to.reset(); from.reset(); from.fit(to); if (body) { from.follow(body); from.meshes.forEach(relight); } const mesh = mainOf(to), other = joined(from), set = fromText(faces, sizeOf(other)); if (!mesh.weights || !other.weights || !other.normals || !other.uv || mesh.renderer.m_Bones.length !== mesh.bind.length) fail("model_mesh_unsupported");
  const lists = []; { let t = 0; for (const part of other.parts) { const list = []; for (let i = 0; i < part.length; i += 3, t++) if (set[t]) list.push(part[i], part[i + 1], part[i + 2]); lists.push(list); } } const all = lists.flat(); if (!all.length) fail("graft_empty");
  const used = [...new Set(all)].sort((a, b) => a - b), {stand} = other, low = [1e9, 1e9, 1e9], high = [-1e9, -1e9, -1e9]; for (const v of used) for (let r = 0; r < 3; r++) { low[r] = Math.min(low[r], stand.points[v * 3 + r]); high[r] = Math.max(high[r], stand.points[v * 3 + r]); }
  // The bones of the body are there already; the others come with all that hangs between them and the body, and with the ends that swing.
  const swinging = new Set(from.scripts.filter(row => row.kind === "ActorSwingDynamicBone").map(row => row.owner)), home = bone => { for (let up = bone; up; up = from.bones.get(up.parent)) if (fixed(up.name) && to.byName.has(up.name)) return to.byName.get(up.name); return null; };
  const wanted = new Set(), take = bone => { for (let up = bone; up && !(fixed(up.name) && to.byName.has(up.name)); up = from.bones.get(up.parent)) { if (!from.bones.has(up.parent) || wanted.has(up.id)) return; wanted.add(up.id); } };
  for (const v of used) for (let k = v * 4; k < v * 4 + 4; k++) if (other.weights[k]) { const bone = from.bones.get(other.bones[other.joints[k]]); if (bone && home(bone)) take(bone); }
  for (let more = true; more;) { more = false; for (const bone of from.bones.values()) if (!wanted.has(bone.id) && wanted.has(bone.parent) && swinging.has(bone.id)) { wanted.add(bone.id); more = true; } }
  const bones = [], walk = bone => { bones.push(bone); for (const child of from.bones.values()) if (child.parent === bone.id && wanted.has(child.id)) walk(child); }; for (const bone of from.bones.values()) if (wanted.has(bone.id) && !wanted.has(bone.parent)) walk(bone); // Each after its parent.
  // What each point hangs on: a bone that comes along, by its number in ``bones``, or one of this outfit, by its number in the mesh after them.
  const own = new Map(bones.map((bone, i) => [bone.id, i])), there = new Map(mesh.bones.map((id, i) => [id, i])), world = to.world(), still = mesh.bind.map((matrix, i) => multiply(world.get(mesh.bones[i]) ?? matrix, matrix));
  const joints = used.map(v => { const weights = new Map(); for (let k = v * 4; k < v * 4 + 4; k++) { const w = other.weights[k]; if (!w) continue; const bone = from.bones.get(other.bones[other.joints[k]]); let j = own.get(bone?.id); if (j === undefined) { for (let up = home(bone); up; up = to.bones.get(up.parent)) if (there.has(up.id)) { j = there.get(up.id); break; } j = bones.length + (j ?? 0); } weights.set(j, (weights.get(j) ?? 0) + w); }
    const sum = [...weights.values()].reduce((a, b) => a + b, 0) || 1, list = [...weights].map(([j, w]) => [j, w / sum]), rest = list.reduce((m, [j, w]) => m.map((x, k) => x + (j < bones.length ? UNIT[k] : still[j - bones.length][k]) * w), new Array(16).fill(0)); return {list, back: list.every(([j]) => j < bones.length) ? null : turnBack(rest)}; });
  return {to, from, mesh, other, lists, all, used, stand, joints, bones, wanted, home, world, old: from.world(), centre: low.map((v, r) => (v + high[r]) / 2)};
}

/** Where the bones and the points of a prepared part go: ``bones`` with their place, turn and size below their parents, their matrices ``bind``,
 *  and points, normals and tangents as the mesh keeps them. */
export function lay({from, other, used, stand, joints, bones, wanted, home, world, old, centre}, place) {
  const moved = placing(place, centre), size = Math.hypot(moved[0], moved[1], moved[2]), now = new Map(), locals = [], bind = [];
  for (const bone of bones) { const up = wanted.has(bone.parent), base = up ? now.get(bone.parent) : world.get(home(from.bones.get(bone.parent)).id); let local;
    if (up) local = {p: Object.fromEntries(Object.entries(bone.p).map(([k, v]) => [k, v * size])), q: {...bone.q}, s: {...bone.s}}; else { local = partsOf(multiply(turnBack(base), multiply(moved, old.get(bone.id)))); for (const axis of ["x", "y", "z"]) local.s[axis] /= size; } // The size goes into the lengths: a bone with a size of its own would swing in another way.
    const at = multiply(base, compose(local.p, local.q, local.s)); now.set(bone.id, at); locals.push(local); bind.push(turnBack(at)); }
  const points = new Float32Array(used.length * 3), normals = new Float32Array(used.length * 3), tangents = new Float32Array(used.length * 4);
  used.forEach((v, n) => { const m = joints[n].back, p = [0, 1, 2].map(r => moved[r] * stand.points[v * 3] + moved[4 + r] * stand.points[v * 3 + 1] + moved[8 + r] * stand.points[v * 3 + 2] + moved[12 + r]); points.set(m ? [0, 1, 2].map(r => m[r] * p[0] + m[4 + r] * p[1] + m[8 + r] * p[2] + m[12 + r]) : p, n * 3);
    const way = (values, first) => { const a = [0, 1, 2].map(r => stand.turns[v * 9 + r] * values[first] + stand.turns[v * 9 + 3 + r] * values[first + 1] + stand.turns[v * 9 + 6 + r] * values[first + 2]); let b = [0, 1, 2].map(r => moved[r] * a[0] + moved[4 + r] * a[1] + moved[8 + r] * a[2]); if (m) b = [0, 1, 2].map(r => m[r] * b[0] + m[4 + r] * b[1] + m[8 + r] * b[2]); const long = Math.hypot(...b) || 1; return b.map(x => x / long); };
    normals.set(way(other.normals, v * 3), n * 3); tangents.set(other.tangents ? [...way(other.tangents, v * 4), other.tangents[v * 4 + 3]] : [1, 0, 0, 1], n * 4); });
  return {bones: locals, bind, points, normals, tangents};
}

/** Shows a part of an opened outfit at another place, without a new file. ``model`` is reset afterwards. */
export function preview(model, number, prepared, place) {
  const laid = lay(prepared, place), mesh = mainOf(model), mark = "_g" + number, first = Math.min(...mesh.materials.flatMap((material, i) => numberOf(material) === number ? [(mesh.whole ?? mesh.parts)[i].reduce((a, b) => Math.min(a, b), 1e9)] : [])); if (!Number.isFinite(first)) return; model.reset();
  prepared.bones.forEach((bone, i) => { const own = model.byName.get(bone.name + mark); if (!own) return; const {p, q, s} = laid.bones[i]; Object.assign(own.node.m_LocalPosition, p); Object.assign(own.node.m_LocalRotation, q); Object.assign(own.node.m_LocalScale, s); const at = mesh.bones.indexOf(own.id); if (at >= 0) mesh.originalBind[at] = laid.bind[i].slice(); }); mesh.original.set(laid.points, first * 3); mesh.normals.set(laid.normals, first * 3); mesh.tangents?.set(laid.tangents, first * 4); mesh.form = mesh.sides = mesh.round = mesh.weld = mesh.ways = undefined; model.grown = undefined; model.reset();
}
/** Which grafted part a material belongs to; 0 for those of the outfit itself. */
export const numberOf = material => Number(/^g(\d+)_/.exec(material?.name ?? "")?.[1] ?? 0);

/** A number for one more part: no part of the recipe has it, and none that is already in the file, as in a mod that was made from a 3D file. */
export const nextNumber = (model, grafts) => 1 + Math.max(0, ...grafts.map(row => row.id), ...model.materials.map(numberOf));

/** Puts chosen triangles of the outfit ``raw`` on the outfit of ``bundle``, which is changed. ``place``: see PLACE; ``number`` tells the parts of an outfit
 *  apart. Tells what came along. */
export function graft(bundle, {raw, faces, place, number, body}) {
  const to = new Model(bundle), from = new Model(new Bundle(raw)), {assets} = to, mark = "_g" + number, prepared = prepare(to, from, {faces, body}), {lists, all, used, joints, bones, wanted, home} = prepared, laid = lay(prepared, place), {mesh, other} = prepared;
  const order = new Map(used.map((v, i) => [v, i])), count = mesh.count + used.length; if (count > MOST) fail("file_too_many_points", String(count));
  const ids = new Map(); let next = 0x6772616674000000n + (BigInt(number) << 20n); const fresh = () => { do next++; while (assets.byId.has(next)); return next; }; for (const bone of bones) ids.set(bone.id, {transform: fresh(), object: fresh(), parts: []});
  const children = new Map(); for (const bone of bones) { const own = ids.get(bone.id); own.parent = wanted.has(bone.parent) ? ids.get(bone.parent).transform : home(from.bones.get(bone.parent)).id; children.set(own.parent, [...children.get(own.parent) ?? [], own.transform]); }

  // ---- Objects to add. A type that the file lacks comes from the other one.
  const rows = [], types = [], typeOf = new Map(), typeFor = (kind, name) => { const key = name ?? kind; if (typeOf.has(key)) return typeOf.get(key); let found = -1; if (name) { found = assets.types.findIndex(type => type.kind === 114 && assets.scripts[type.script]?.id === SCRIPTS[name]); if (found < 0) { const own = from.assets.types.find(type => type.kind === 114 && from.assets.scripts[type.script]?.id === SCRIPTS[name]), file = scriptFile(name); if (own && file !== null) { found = assets.types.length + types.length; types.push([from.assets.bytes.subarray(own.from, own.to), {file, id: SCRIPTS[name]}, own.tree]); } } } else found = assets.types.findIndex(type => type.kind === CLASS[kind]); typeOf.set(key, found); return found; };
  const treeOf = type => type < assets.types.length ? assets.types[type].tree : types[type - assets.types.length][2], add = (id, type, value) => { rows.push({id, type, raw: assets.pack({tree: treeOf(type)}, value)}); return id; };
  const outside = to.scripts.find(row => row.value.m_Script.m_FileID)?.value.m_Script.m_FileID ?? 0; // Some outfits keep the names of their components in a file of their own.
  /** In which file the description of a component is; it is copied when this outfit has to have it itself. */
  function scriptFile(name) { if (outside) return outside; const id = SCRIPTS[name]; if (assets.byId.has(id) || rows.some(row => row.id === id)) return 0; const row = from.assets.byId.get(id), type = row && typeFor("MonoScript"); if (!row || type < 0) return null; rows.push({id, type, raw: from.assets.bytes.slice(row.start, row.start + row.size)}); return 0; }


  // ---- Components of these bones: how they swing, and small helpers that follow a joint.
  const components = new Map(), kept = from.scripts.filter(row => ids.has(row.owner) && ["ActorSwingDynamicBone", "VLActorExpressionBone"].includes(row.kind) && typeFor(null, row.kind) >= 0); for (const row of kept) components.set(row.id, fresh());
  const script = name => ({m_FileID: scriptFile(name), m_PathID: SCRIPTS[name]}), chains = new Map(), attach = (holder, id) => { const own = holder && ids.get(holder.id); if (own) own.parts.push(id); else { const at = home(holder)?.node.m_GameObject.m_PathID; chains.set(at, [...chains.get(at) ?? [], id]); } };
  // The simple bodies that keep the cloth off belong to the cut (see model.js). A part brings those of its outfit, and bits of their own keep them
  // apart from the others: the game compares a swinging bone with a body only when their masks share a bit.
  const movers = kept.filter(row => row.kind === "ActorSwingDynamicBone"), groups = new Map(), maskOf = new Map(movers.map(row => [row.id, 0])); for (const row of from.scripts) if (row.kind === "ActorSwingStaticBone" && row.value.m_Enabled && (ids.has(row.owner) || home(from.bones.get(row.owner))) && typeFor(null, row.kind) >= 0) { const hit = movers.map(item => item.value.dynamicCollider.collisionMask & row.value.staticCollider.collisionMask ? 1 : 0).join(""); if (hit.includes("1")) groups.set(hit, [...groups.get(hit) ?? [], row]); }
  if (groups.size) { let taken = 0; const others = to.scripts.flatMap(({value}) => [value.dynamicCollider, value.staticCollider]).filter(Boolean); for (const {collisionMask: mask} of others) if (mask > 0) taken |= mask; const free = []; for (let bit = 30; bit > 15; bit--) if (!(taken >> bit & 1)) free.push(1 << bit); let used = 0;
    [...groups].forEach(([hit, rows2], i) => { const bit = free[Math.min(i, free.length - 1)] ?? 0; used |= bit; movers.forEach((row, n) => { if (hit[n] === "1") maskOf.set(row.id, maskOf.get(row.id) | bit); }); for (const row of rows2) { const holder = from.bones.get(row.owner), id = fresh(), at = ids.get(holder.id)?.object ?? home(holder).node.m_GameObject.m_PathID; add(id, typeFor(null, row.kind), {...row.value, m_GameObject: link(at), m_Script: script(row.kind), staticCollider: {...row.value.staticCollider, collisionMask: bit}}); attach(holder, id); } });
    for (const owner of others) if (owner.collisionMask & used) assets.set(owner, "collisionMask", owner.collisionMask & ~used); }
  for (const row of kept) { const own = ids.get(row.owner), value = {...row.value, m_GameObject: link(own.object), m_Script: script(row.kind)};
    if (row.kind === "ActorSwingDynamicBone") { const guide = row.value.referenceLimitInfo; if (guide) value.referenceLimitInfo = {...guide, bone: link(components.get(guide.bone.m_PathID) ?? 0n)}; if (groups.size) value.dynamicCollider = {...value.dynamicCollider, collisionMask: maskOf.get(row.id)}; }
    else { const seen = from.bones.get(row.value._referenceBone.m_PathID), id = seen && (ids.get(seen.id)?.transform ?? to.byName.get(seen.name)?.id); if (!id) continue; value._referenceBone = link(id); }
    own.parts.push(add(components.get(row.id), typeFor(null, row.kind), value)); }
  const swung = kept.filter(row => row.kind === "ActorSwingDynamicBone").length;
  // Neighbours of a skirt keep a line between them. Only those that came along side by side still do.
  let lines = 0; for (const row of from.scripts) if (row.kind === "ActorSwingChain" && row.value.m_Enabled && typeFor(null, "ActorSwingChain") >= 0) { const holder = from.bones.get(row.owner), at = holder && (ids.get(holder.id)?.object ?? home(holder)?.node.m_GameObject.m_PathID); if (!at) continue;
    const runs = []; for (const layer of row.value.chains.layers) { let run = []; const close = () => { if (run.length > 1) runs.push({...layer, bones: run}); run = []; }; for (const bone of layer.bones) { const id = components.get(bone.m_PathID); if (id) run.push(link(id)); else close(); } close(); } if (!runs.length) continue;
    const id = fresh(); add(id, typeFor(null, "ActorSwingChain"), {...row.value, m_GameObject: link(at), m_Script: script("ActorSwingChain"), rootBones: row.value.rootBones.filter(bone => components.has(bone.m_PathID)).map(bone => link(components.get(bone.m_PathID))), chains: {...row.value.chains, layers: runs}}); lines++; attach(holder, id); }
  for (const [at, bone] of bones.entries()) { const own = ids.get(bone.id), {p, q, s} = laid.bones[at], old = from.assets.read(from.assets.byId.get(bone.node.m_GameObject.m_PathID));
    add(own.transform, typeFor("Transform"), {...bone.node, m_GameObject: link(own.object), m_LocalPosition: p, m_LocalRotation: q, m_LocalScale: s, m_Father: link(own.parent), m_Children: (children.get(own.transform) ?? []).map(link)});
    add(own.object, typeFor("GameObject"), {...old, m_Name: bone.name + mark, m_Component: [own.transform, ...own.parts].map(id => ({component: link(id)}))}); }

  // ---- Materials with their pictures.
  const store = bundle.nodes.find(node => !node.assets && /\.resS$/.test(node.path)), pictures = new Map(), materials = [], flags = other.links; const listFor = new Map(); lists.forEach((list, i) => { for (const texture of Object.values(other.materials[i].slots)) listFor.set(texture, [...listFor.get(texture) ?? [], ...list]); });
  const shaderFile = file => { if (!file) return fail("graft_material"); const at = assets.files.indexOf(from.assets.files[file - 1]); return at < 0 ? fail("graft_material") : at + 1; };
  const pictureOf = id => { if (pictures.has(id)) return pictures.get(id); const texture = from.textures.get(id); if (!texture) return 0n; const value = from.assets.read(from.assets.byId.get(id)), data = texture.block && listFor.has(texture) ? thinned(texture, other.uv, listFor.get(texture)) : texture.raw; let stream = {offset: 0n, size: 0, path: ""};
    if (store) { const at = store.bytes.length + (-store.bytes.length & 15), bytes = new Uint8Array(at + data.length); bytes.set(store.bytes); bytes.set(data, at); store.bytes = bytes; store.size = bytes.length; const cab = bundle.nodes.find(node => node.assets).path; stream = {offset: BigInt(at), size: data.length, path: `archive:/${cab}/${store.path}`}; }
    const made = add(fresh(), typeFor("Texture2D"), {...value, m_Name: `g${number}_${value.m_Name}`, "image data": store ? new Uint8Array(0) : data.slice(), m_StreamData: stream}); pictures.set(id, made); return made; };
  const slots = lists.map((list, i) => { if (!list.length) return null; const object = from.assets.byId.get(flags[i].m_PathID); if (!object || flags[i].m_FileID) fail("graft_material"); const value = from.assets.read(object), saved = value.m_SavedProperties;
    const id = add(fresh(), typeFor("Material"), {...value, m_Name: `g${number}_${value.m_Name}`, m_Shader: {m_FileID: shaderFile(value.m_Shader.m_FileID), m_PathID: value.m_Shader.m_PathID}, m_SavedProperties: {...saved, m_TexEnvs: saved.m_TexEnvs.map(({first, second}) => ({first, second: {...second, m_Texture: link(second.m_Texture.m_FileID ? 0n : pictureOf(second.m_Texture.m_PathID))}}))}}); materials.push(id); return list; }).filter(Boolean);

  // ---- The mesh with more points, bones and parts.
  const lastBones = [...mesh.bones, ...bones.map(bone => ids.get(bone.id).transform)], binds = [...mesh.bind, ...laid.bind], boxes = [], jointOf = j => j < bones.length ? mesh.bones.length + j : j - bones.length;
  const strides = mesh.thick ? [40, 12, 32] : STRIDES, object = assets.byId.get(mesh.renderer.m_Mesh.m_PathID), value = assets.read(object), old = value.m_VertexData.m_DataSize, startsOf = size => { const out = [0, 0, 0]; for (let s = 1; s < 3; s++) { const end = out[s - 1] + strides[s - 1] * size; out[s] = end + (-end & 15); } return out; }, before = startsOf(mesh.count), after = startsOf(count);
  if (old.length !== before[2] + strides[2] * mesh.count) fail("model_mesh_unsupported"); const data = new Uint8Array(after[2] + strides[2] * count), view = new DataView(data.buffer); for (let s = 0; s < 3; s++) data.set(old.subarray(before[s], before[s] + strides[s] * mesh.count), after[s]);
  used.forEach((v, n) => { const at = mesh.count + n, q = laid.points.subarray(n * 3, n * 3 + 3); [...q, ...laid.normals.subarray(n * 3, n * 3 + 3), ...laid.tangents.subarray(n * 4, n * 4 + 4)].forEach((x, k) => view.setFloat32(at * 40 + k * 4, x, true));
    for (let k = 0; k < 4; k++) { const value = other.colors ? other.colors[v * 4 + k] : 1; if (mesh.thick) view.setUint16(after[1] + at * 12 + k * 2, halfOf(value), true); else view.setUint8(after[1] + at * 8 + k, Math.round(Math.min(1, value) * 255)); } for (let k = 0; k < 2; k++) view.setUint16(after[1] + (at + 1) * strides[1] - 4 + k * 2, halfOf(other.uv[v * 2 + k]), true);
    joints[n].list.forEach(([own, w], k) => { const j = jointOf(own), b = binds[j], box = boxes[j] ??= [[1e9, 1e9, 1e9], [-1e9, -1e9, -1e9]]; view.setFloat32(after[2] + at * 32 + k * 4, w, true); view.setUint32(after[2] + at * 32 + 16 + k * 4, j, true); for (let r = 0; r < 3; r++) { const x = b[r] * q[0] + b[4 + r] * q[1] + b[8 + r] * q[2] + b[12 + r]; box[0][r] = Math.min(box[0][r], x); box[1][r] = Math.max(box[1][r], x); } }); });
  const wide = value.m_IndexFormat === 1, step = wide ? 4 : 2, first = value.m_IndexBuffer.length, index = new Uint8Array(first + all.length * step), indexes = new DataView(index.buffer), corner = ([x, y, z]) => ({x, y, z}); index.set(value.m_IndexBuffer); let place2 = first;
  value.m_SubMeshes = [...value.m_SubMeshes, ...slots.map(list => { const row = {...value.m_SubMeshes[0], firstByte: place2, indexCount: list.length, topology: 0, baseVertex: 0, firstVertex: mesh.count, vertexCount: used.length}; for (const v of list) { const i = mesh.count + order.get(v); if (wide) indexes.setUint32(place2, i, true); else indexes.setUint16(place2, i, true); place2 += step; } return row; })];
  const paths = id => { const names = []; for (let at = id; at;) { const bone = bones.find(item => ids.get(item.id).transform === at); if (bone) { names.unshift(bone.name + mark); at = ids.get(bone.id).parent; } else { const up = to.bones.get(at); if (!up || !to.bones.has(up.parent)) break; names.unshift(up.name); at = up.parent; } } return names.join("/"); };
  value.m_BindPose = [...value.m_BindPose, ...laid.bind.map(m => { return Object.fromEntries([0, 1, 2, 3].flatMap(r => [0, 1, 2, 3].map(c => [`e${r}${c}`, m[c * 4 + r]]))); })]; value.m_BoneNameHashes = [...value.m_BoneNameHashes, ...lastBones.slice(mesh.bind.length).map(id => crc32(paths(id)))];
  const none = {m_Min: corner([Infinity, Infinity, Infinity]), m_Max: corner([-Infinity, -Infinity, -Infinity])}; value.m_BonesAABB = lastBones.map((_, i) => { const now = value.m_BonesAABB[i] ?? none, box = boxes[i]; return box ? {m_Min: corner(["x", "y", "z"].map((axis, r) => Math.min(now.m_Min[axis], box[0][r]))), m_Max: corner(["x", "y", "z"].map((axis, r) => Math.max(now.m_Max[axis], box[1][r])))} : now; });
  value.m_IndexBuffer = index; value.m_VertexData = {...value.m_VertexData, m_VertexCount: count, m_DataSize: data};

  // ---- Into the file: first the new objects, then the changed ones.
  const holder = assets.objects.find(row => row.type === "SkinnedMeshRenderer" && assets.read(row).m_Mesh.m_PathID === object.id).id, renderer = assets.read(assets.byId.get(holder)); renderer.m_Bones = lastBones.map(link); renderer.m_Materials = [...renderer.m_Materials, ...materials.map(link)]; for (const axis of ["x", "y", "z"]) renderer.m_AABB.m_Extent[axis] *= 1.2;
  const changes = [[object.id, value], [holder, renderer]]; for (const [id, list] of children) if (to.bones.has(id)) { const node = assets.read(assets.byId.get(id)); changes.push([id, {...node, m_Children: [...node.m_Children, ...list.map(link)]}]); } for (const [id, list] of chains) { const node = assets.read(assets.byId.get(id)); changes.push([id, {...node, m_Component: [...node.m_Component, ...list.map(item => ({component: link(item)}))]}]); }
  const list = assets.objects.find(row => row.type === "AssetBundle"), table = assets.read(list), [entry] = table.m_Container; if (table.m_Container.length !== 1 || entry.second.preloadSize !== table.m_PreloadTable.length) fail("model_container_unsupported"); entry.second.preloadSize += rows.length; table.m_PreloadTable = [...table.m_PreloadTable, ...rows.map(row => link(row.id))]; changes.push([list.id, table]);
  const packed = changes.map(([id, item]) => [id, assets.pack(assets.byId.get(id), item)]), node = bundle.nodes.find(item => item.assets === assets), grown = new assets.constructor(assets.add(rows, types)); for (const [id, bytes] of packed) grown.replace(grown.byId.get(id), bytes);
  node.assets = grown; node.bytes = grown.bytes; bundle.assets[bundle.assets.indexOf(assets)] = grown; return {triangles: all.length / 3, points: used.length, bones: bones.length, swinging: swung, chains: lines};
}
