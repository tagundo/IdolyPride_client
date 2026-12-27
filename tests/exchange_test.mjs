// SPDX-License-Identifier: AGPL-3.0-or-later
// Outfits as GLB and FBX files and back, on a made-up outfit.
import assert from "node:assert/strict";
import {deflateSync} from "node:zlib";
import {Bundle} from "../mod-editor/bundle.js";
import {putMeshes, sceneOf} from "../mod-editor/exchange.js";
import {readFbx, writeFbx} from "../mod-editor/fbx.js";
import {readGlb, writeGlb} from "../mod-editor/glb.js";
import {Model} from "../mod-editor/model.js";
import {decodePng, encodePng, inflate} from "../mod-editor/png.js";
import {encode, person} from "./made_up_outfit.mjs";

const near = (a, b, by = 1e-5) => assert.ok(Math.abs(a - b) < by, `${a} is not ${b}`), all = (a, b, by) => { assert.equal(a.length, b.length); a.forEach((v, i) => near(v, b[i], by)); }, open = raw => { const model = new Model(new Bundle(raw)); model.reset(); return model; };

// What a file holds can be written again byte by byte.
{ const {assets: [assets]} = new Bundle(person()); for (const object of assets.objects) assert.deepEqual(assets.pack(object, assets.read(object)), assets.bytes.slice(object.start, object.start + object.size)); }

// zlib in all its forms, and pictures with every value kept.
{ const mixed = Uint8Array.from({length: 70000}, (_, i) => i % 251 ^ i >> 7), noise = Uint8Array.from({length: 70000}, (_, i) => Math.imul(i, 2654435761) >>> 24), short = encode("aaaaaaaaaabcbcbcbc"); for (const [data, options] of [[mixed, {}], [mixed, {strategy: 4}], [noise, {level: 0}], [noise, {level: 9}], [short, {}], [new Uint8Array(0), {}]]) assert.deepEqual(inflate(deflateSync(data, options), data.length), data);
  assert.throws(() => inflate(deflateSync(mixed).subarray(0, 40), mixed.length), /file_invalid/); assert.throws(() => inflate(deflateSync(mixed), 100), /file_invalid/);
  const pixels = Uint8Array.from({length: 7 * 5 * 4}, (_, i) => i * 37), file = await encodePng(pixels, 7, 5), back = decodePng(file); assert.deepEqual([...back.pixels], [...pixels]); assert.deepEqual([back.width, back.height, back.alpha], [7, 5, true]);
  // The five ways in which a row can refer to its neighbours, without transparency.
  const rgb = Uint8Array.from({length: 4 * 5 * 3}, (_, i) => i * 71), rows = []; for (let y = 0; y < 5; y++) { rows.push(y); for (let x = 0; x < 12; x++) { const at = (r, c) => r < 0 || c < 0 ? 0 : rgb[r * 12 + c], a = at(y, x - 3), b = at(y - 1, x), c = x < 3 ? 0 : at(y - 1, x - 3), p = a + b - c, d = [a, b, c].map(v => Math.abs(p - v)); rows.push(rgb[y * 12 + x] - [0, a, b, a + b >> 1, d[0] <= d[1] && d[0] <= d[2] ? a : d[1] <= d[2] ? b : c][y] & 255); } }
  const chunk = (name, data) => { const out = new Uint8Array(12 + data.length); new DataView(out.buffer).setUint32(0, data.length); out.set(encode(name), 4); out.set(data, 8); return [...out]; }, made = decodePng(Uint8Array.from([137, 80, 78, 71, 13, 10, 26, 10, ...chunk("IHDR", [0, 0, 0, 4, 0, 0, 0, 5, 8, 2, 0, 0, 0]), ...chunk("IDAT", deflateSync(Uint8Array.from(rows))), ...chunk("IEND", [])])); assert.equal(made.alpha, false); assert.deepEqual([...made.pixels].filter((_, i) => i % 4 < 3), [...rgb]); }

// Both formats give back the same points on the same bones, in Unity's directions, with the picture.
const model = open(person()), scene = sceneOf("mdl_chr_aa-idol-00_body", model), files = {glb: writeGlb(scene, new Map()), fbx: writeFbx(scene, new Map())}, mesh = model.meshes[0]; assert.deepEqual([scene.name, scene.bones.map(bone => bone.name)], ["mdl_chr_aa-idol-00", ["Pelvis", "Head", "LeftFrontSkirt1_S", "LeftFrontSkirt2_S"]]); near(scene.bones[2].translation[0], -.1);
for (const [kind, read] of [["glb", readGlb], ["fbx", readFbx]]) { const {parts: [part], pictures} = read(files[kind]); assert.equal(pictures.size, 0); assert.equal(part.triangles.length, 3); const order = [...mesh.parts[0]]; // Points without a triangle do not survive a polygon format.
  [...part.triangles].forEach((i, k) => { const j = order[k]; all([...part.points.subarray(i * 3, i * 3 + 3)], [...mesh.positions.slice(j * 3, j * 3 + 3)]); all([...part.uv.subarray(i * 2, i * 2 + 2)], [...mesh.uv.subarray(j * 2, j * 2 + 2)]); assert.deepEqual(part.joints[i], [model.bones.get(mesh.bones[mesh.joints[j * 4]]).name]); near(part.weights[i][0], 1); }); }
{ const png = await encodePng(new Uint8Array(16).fill(9), 2, 2), painted = {...scene, materials: [{name: "m_bdy.001", cut: false, picture: "t"}]}; for (const [read, raw] of [[readGlb, writeGlb(painted, new Map([["t", png]]))], [readFbx, writeFbx(painted, new Map([["t", png]]))]]) { const {pictures, parts} = read(raw); assert.deepEqual(pictures.get("m_bdy").data, png); assert.equal(parts[0].material, "m_bdy"); } }

// A model with more points takes the place of the old one; what the file does not say comes from the nearest point.
{ const target = open(person()), corner = [...mesh.positions], grid = {name: "New", material: "strange", points: [], normals: null, uv: [], joints: [], weights: [], triangles: []}; for (let i = 0; i < 12; i++) for (let k = 0; k < 12; k++) { grid.points.push(corner[6] + i * .01, corner[7] + k * .01, 0); grid.uv.push(i / 12, k / 12); grid.joints.push(i < 6 ? ["LeftFrontSkirt1_S", "Invented"] : []); grid.weights.push(i < 6 ? [.75, .25] : []); if (i && k) { const at = i * 12 + k; grid.triangles.push(at, at - 1, at - 13, at, at - 13, at - 12); } }
  Object.assign(grid, {points: Float32Array.from(grid.points), uv: Float32Array.from(grid.uv), triangles: Uint32Array.from(grid.triangles), normals: Float32Array.from({length: 432}, (_, i) => i % 3 === 2 ? 1 : 0)}); assert.deepEqual(putMeshes(target, [grid]), {bones: ["Invented"], materials: ["strange"]});
  const saved = open(target.bundle.save()), [now] = saved.meshes, value = saved.assets.read(saved.assets.byId.get(201n)); assert.deepEqual([now.count, now.parts[0].length, value.m_SubMeshes[0].vertexCount, value.m_BonesAABB.length], [144, 726, 144, 4]); assert.deepEqual([...now.parts[0]], [...grid.triangles]); all([...now.positions], [...grid.points], 1e-6); all([...now.uv], [...grid.uv], 1e-3); for (let i = 0; i < 144; i++) near([0, 1, 2, 3].reduce((sum, k) => sum + now.weights[i * 4 + k], 0), 1);
  const named = i => [0, 1, 2, 3].filter(k => now.weights[i * 4 + k] > 0).map(k => saved.bones.get(now.bones[now.joints[i * 4 + k]]).name); assert.ok(named(0).includes("LeftFrontSkirt1_S")); assert.equal(named(143).length, 1); all([...now.tangents.subarray(0, 4)], [0, 0, 1, 0]); near(value.m_LocalAABB.m_Extent.x, .055, 1e-6); assert.ok(target.bundle.save().length < person().length + 20000); }
{ const target = open(person()), many = {name: "", material: "", points: new Float32Array(66000 * 3), normals: new Float32Array(66000 * 3), uv: new Float32Array(132000), joints: [], weights: [], triangles: new Uint32Array(3)}; assert.throws(() => putMeshes(target, [many]), /file_too_many_points/); }

// Files that cannot be read say why.
for (const [read, raw, code] of [[readGlb, files.glb.slice(0, -9), /file_invalid/], [readGlb, encode("glTF".padEnd(40)), /file_invalid/], [readFbx, files.fbx.slice(0, 900), /file_invalid|file_without_mesh/], [readFbx, encode("; FBX 7.4.0 project file\n".padEnd(90)), /fbx_text/], [readFbx, encode("PK".padEnd(90)), /file_invalid/]]) assert.throws(() => read(raw), code);
{ const raw = files.glb.slice(), at = Buffer.from(raw).indexOf('"asset"'), said = encode('"extensionsRequired":["KHR_draco_mesh_compression"],'), size = new DataView(raw.buffer).getUint32(12, true), json = new Uint8Array(size + said.length + (-said.length & 3)).fill(32); json.set(raw.subarray(20, at)); json.set(said, at - 20); json.set(raw.subarray(at, 20 + size), at - 20 + said.length); const out = new Uint8Array(raw.length + json.length - size); out.set(raw.subarray(0, 20)); out.set(json, 20); out.set(raw.subarray(20 + size), 20 + json.length); const view = new DataView(out.buffer); view.setUint32(8, out.length, true); view.setUint32(12, json.length, true); assert.throws(() => readGlb(out), /file_compressed/); }
console.log("3D files hold");
