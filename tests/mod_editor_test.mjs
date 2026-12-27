// SPDX-License-Identifier: AGPL-3.0-or-later
// The editor's own rules on made-up data; tests/test_mod_editor.py runs it. No game file is needed.
import assert from "node:assert/strict";
import {writeFileSync} from "node:fs";
import {Bundle, lz4Decode, lz4Encode} from "../mod-editor/bundle.js";
import {decodeBlock, decodeImage, encodeBlock, encodeChanges} from "../mod-editor/astc.js";
import {stages} from "../mod-editor/look.js";
import {multiply, Model, colorRule, recolor, shape, swingKind, toLab, toRgb} from "../mod-editor/model.js";
import {neededFiles} from "../mod-editor/worker.js";
import {readZip, writeZip} from "../mod-editor/zip.js";

// ---- A bundle writer for the test: objects from descriptions of their types ----
const f = (type, name, value, children) => ({type, name, value, children});
const text = (name, value) => ({type: "string", name, value}), pointer = (name, id) => f("PPtr<Object>", name, null, [f("int", "m_FileID", 0), f("SInt64", "m_PathID", BigInt(id))]);
const vector = (name, x, y, z) => f("Vector3f", name, null, [f("float", "x", x), f("float", "y", y), f("float", "z", z)]);
const list = (name, items, sample) => ({type: "vector", name, items, sample: items[0] ?? sample});
class Writer { constructor() { this.parts = []; this.size = 0; } raw(bytes) { this.parts.push(bytes); this.size += bytes.length; } number(kind, value, little = true) { const view = new DataView(new ArrayBuffer({Int8: 1, Uint8: 1, Int16: 2, Uint16: 2, Int32: 4, Uint32: 4, Float32: 4, BigInt64: 8}[kind])); view["set" + kind](0, value, little); this.raw(new Uint8Array(view.buffer)); }
  align(step) { if (this.size % step) this.raw(new Uint8Array(step - this.size % step)); } bytes() { const out = new Uint8Array(this.size); let at = 0; for (const part of this.parts) { out.set(part, at); at += part.length; } return out; } }
const KIND = {int: "Int32", "unsigned int": "Uint32", SInt64: "BigInt64", float: "Float32", UInt8: "Uint8"}, encode = value => new TextEncoder().encode(value);
function writeValue(out, node) {
  if (node.type === "string") { const raw = encode(node.value); out.number("Int32", raw.length); out.raw(raw); out.align(4); }
  else if (node.type === "TypelessData") { out.number("Int32", node.value.length); out.raw(node.value); out.align(4); }
  else if (node.type === "vector") { out.number("Int32", node.items.length); for (const item of node.items) writeValue(out, item); out.align(4); }
  else if (node.children) for (const child of node.children) writeValue(out, child); else out.number(KIND[node.type], node.value);
}
function writeTree(node, level, rows) { const add = (l, type, name, align) => rows.push([l, type, name, align ? 0x4000 : 0]);
  if (node.type === "string") { add(level, "string", node.name); add(level + 1, "Array", "Array", true); add(level + 2, "int", "size"); add(level + 2, "char", "data"); }
  else if (node.type === "TypelessData") { add(level, "TypelessData", node.name, true); add(level + 1, "int", "size"); add(level + 1, "UInt8", "data"); }
  else if (node.type === "vector") { add(level, "vector", node.name); add(level + 1, "Array", "Array", true); add(level + 2, "int", "size"); writeTree({...node.sample, name: "data"}, level + 2, rows); }
  else { add(level, node.type, node.name); for (const child of node.children ?? []) writeTree(child, level + 1, rows); } return rows; }
function makeBundle(objects) {
  const meta = new Writer(), data = new Writer(), table = [];
  meta.raw(encode("0.0.0\0")); meta.number("Int32", 13); meta.number("Uint8", 1); meta.number("Int32", objects.length);
  for (const {tree} of objects) { const rows = writeTree(tree, 0, []), strings = new Writer(); meta.number("Int32", tree.type === "MonoBehaviour" ? 114 : 1); meta.number("Uint8", 0); meta.number("Int16", -1); if (tree.type === "MonoBehaviour") meta.raw(new Uint8Array(16)); meta.raw(new Uint8Array(16));
    meta.number("Int32", rows.length); const nodes = new Writer(); for (const [level, type, name, flags] of rows) { const places = [type, name].map(value => { const at = strings.size; strings.raw(encode(value + "\0")); return at; }); nodes.number("Int16", 1); nodes.number("Uint8", level); nodes.number("Uint8", 0); nodes.number("Uint32", places[0]); nodes.number("Uint32", places[1]); nodes.number("Int32", -1); nodes.number("Int32", 0); nodes.number("Int32", flags); nodes.raw(new Uint8Array(8)); }
    meta.number("Int32", strings.size); meta.raw(nodes.bytes()); meta.raw(strings.bytes()); meta.number("Int32", 0); }
  meta.number("Int32", objects.length); objects.forEach(({id, tree}, index) => { data.align(16); const start = data.size; const body = new Writer(); writeValue(body, tree); data.raw(body.bytes()); table.push([id, start, body.size, index]); });
  for (const [id, start, size, index] of table) { while ((meta.size + 48) % 4) meta.number("Uint8", 0); meta.number("BigInt64", BigInt(id)); meta.number("BigInt64", BigInt(start)); meta.number("Uint32", size); meta.number("Int32", index); }
  const first = Math.ceil((48 + meta.size) / 16) * 16, file = new Writer(); file.raw(new Uint8Array(8)); file.number("Uint32", 22, false); file.raw(new Uint8Array(8)); file.number("Uint32", meta.size, false); file.number("BigInt64", BigInt(first + data.size), false); file.number("BigInt64", BigInt(first), false); file.raw(new Uint8Array(8)); file.raw(meta.bytes()); file.align(16); file.raw(data.bytes());
  const body = file.bytes(), info = new Writer(); info.raw(new Uint8Array(16)); info.number("Int32", 1, false); info.number("Uint32", body.length, false); info.number("Uint32", body.length, false); info.number("Uint16", 0, false); info.number("Int32", 1, false); info.number("BigInt64", 0n, false); info.number("BigInt64", BigInt(body.length), false); info.number("Uint32", 4, false); info.raw(encode(CAB + "\0"));
  const head = new Writer(); head.raw(encode("UnityFS\0")); head.number("Uint32", 8, false); head.raw(encode("5.x.x\x000.0.0\0")); const size = 8 + 4 + 12 + 20; const start = Math.ceil(size / 16) * 16, total = Math.ceil((start + info.size) / 16) * 16 + body.length; head.number("BigInt64", BigInt(total), false); head.number("Uint32", info.size, false); head.number("Uint32", info.size, false); head.number("Uint32", 0x240, false); head.align(16); head.raw(info.bytes()); head.align(16); head.raw(body); return head.bytes();
}
const CAB = "CAB-00112233445566778899aabbccddeeff";

// A stick figure: pelvis, spine, head, and a skirt of two bones, with one point of cloth for each bone.
function person({hips = 1, skirt = .1, cloth = .05, name = "mdl_chr_aa-idol-00_body"} = {}) {
  const bones = [["root", 0, [0, 0, 0]], ["Pelvis", 1, [0, hips, 0]], ["Head", 2, [0, hips / 2, 0]], ["LeftFrontSkirt1_S", 2, [skirt, 0, 0]], ["LeftFrontSkirt2_S", 4, [skirt, 0, 0]]], world = [[0, 0, 0], [0, hips, 0], [0, hips * 1.5, 0], [skirt, hips, 0], [2 * skirt, hips, 0]];
  const objects = []; bones.forEach(([bone, parent, p], i) => { objects.push({id: 101 + i, tree: f("GameObject", "Base", null, [text("m_Name", i ? bone : name)])}, {id: i + 1, tree: f("Transform", "Base", null, [pointer("m_GameObject", 101 + i), f("Quaternionf", "m_LocalRotation", null, [f("float", "x", 0), f("float", "y", 0), f("float", "z", 0), f("float", "w", 1)]), vector("m_LocalPosition", ...p), vector("m_LocalScale", 1, 1, 1), pointer("m_Father", parent)])}); });
  const count = 4, vertices = new DataView(new ArrayBuffer(count * 32)); [1, 2, 3, 4].forEach((bone, i) => { const p = world[bone]; [p[0] + (bone > 2 ? cloth : 0), p[1], p[2] + (bone === 1 ? cloth : 0), 0, 0, 1].forEach((v, k) => vertices.setFloat32(i * 32 + k * 4, v, true)); vertices.setFloat32(i * 32 + 24, i / 4, true); vertices.setUint32(i * 32 + 28, i, true); });
  const channel = (offset, format, dimension) => f("ChannelInfo", "data", null, [f("UInt8", "stream", 0), f("UInt8", "offset", offset), f("UInt8", "format", format), f("UInt8", "dimension", dimension)]), none = channel(0, 0, 0), channels = Array(14).fill(none); channels[0] = channel(0, 0, 3); channels[1] = channel(12, 0, 3); channels[4] = channel(24, 0, 1); channels[13] = channel(28, 10, 1);
  const cells = [0, 1, 2, 3].flatMap(r => [0, 1, 2, 3].map(c => [r, c])), bind = i => f("Matrix4x4f", "data", null, cells.map(([r, c]) => f("float", `e${r}${c}`, r === c ? 1 : c === 3 ? -world[i][r] : 0)));
  const shapes = f("BlendShapeData", "m_Shapes", null, [list("channels", [], f("int", "data", 0))]), box = [vector("m_Center", 0, 1, 0), vector("m_Extent", 1, 1, 1)];
  objects.push({id: 201, tree: f("Mesh", "Base", null, [text("m_Name", "Geo_Body"), list("m_SubMeshes", [f("SubMesh", "data", null, [f("unsigned int", "firstByte", 0), f("unsigned int", "indexCount", 3), f("unsigned int", "baseVertex", 0)])]), shapes, list("m_BindPose", [1, 2, 3, 4].map(bind)), f("int", "m_IndexFormat", 0), list("m_IndexBuffer", [0, 0, 1, 0, 2, 0].map(v => f("UInt8", "data", v))), f("VertexData", "m_VertexData", null, [f("unsigned int", "m_VertexCount", count), list("m_Channels", channels), {type: "TypelessData", name: "m_DataSize", value: new Uint8Array(vertices.buffer)}])])},
    {id: 202, tree: f("SkinnedMeshRenderer", "Base", null, [pointer("m_Mesh", 201), list("m_Materials", [pointer("data", 0)]), list("m_Bones", [2, 3, 4, 5].map(id => pointer("data", id))), f("AABB", "m_AABB", null, box)])},
    {id: 203, tree: f("MonoScript", "Base", null, [text("m_ClassName", "ActorSwingDynamicBone")])},
    {id: 204, tree: f("MonoBehaviour", "Base", null, [pointer("m_GameObject", 104), pointer("m_Script", 203), f("float", "damping", .4), f("float", "stiffness", .04), f("LimitInfo", "limitInfo", null, ["axisX", "axisY", "axisZ"].map(axis => f("Vector2f", axis, null, [f("float", "x", -10), f("float", "y", 20)])))])},
    {id: 206, tree: f("MonoBehaviour", "Base", null, [pointer("m_GameObject", 105), pointer("m_Script", 203), f("float", "damping", .4), f("float", "stiffness", .04), f("LimitInfo", "limitInfo", null, ["axisX", "axisY", "axisZ"].map(axis => f("Vector2f", axis, null, [f("float", "x", -10), f("float", "y", 20)])))])},
    {id: 205, tree: f("AssetBundle", "Base", null, [text("m_Name", name), list("m_Container", [f("pair", "data", null, [text("first", name), f("AssetInfo", "second", null, [pointer("asset", 101)])])]), text("m_AssetBundleName", name), f("int", "after", 77)])});
  return makeBundle(objects);
}
const near = (a, b, by = 1e-5) => assert.ok(Math.abs(a - b) < by, `${a} is not ${b}`), points = model => { // The points of the mesh on the present bones.
  const [mesh] = model.meshes, world = model.world(); return Array.from({length: mesh.count}, (_, i) => { const joint = mesh.joints[i * 4], m = multiply(world.get(mesh.bones[joint]), mesh.bind[joint]), [x, y, z] = mesh.positions.subarray ? mesh.positions.subarray(i * 3, i * 3 + 3) : mesh.positions.slice(i * 3, i * 3 + 3); return [0, 1, 2].map(k => m[k] * x + m[4 + k] * y + m[8 + k] * z + m[12 + k]); }).flat(); };

// LZ4, also for repeated and for random bytes.
for (const make of [i => i & 7, i => (i * 2654435761 >>> 24), i => i % 97 ^ i >> 9, () => 0]) { const raw = Uint8Array.from({length: 70001}, (_, i) => make(i)), packed = lz4Encode(raw); if (packed) { assert.ok(packed.length < raw.length); assert.deepEqual(lz4Decode(packed, raw.length), raw); } }
assert.throws(() => lz4Decode(new Uint8Array([0x10, 1, 9, 0]), 40), /bundle_block_invalid/);

// A bundle keeps every byte that no edit touches.
{ const raw = person(), bundle = new Bundle(raw), again = new Bundle(bundle.save()); assert.deepEqual(again.nodes[0].bytes, bundle.nodes[0].bytes); assert.equal(new Bundle(bundle.save(9)).assets[0].platform, 9); assert.equal(bundle.assets[0].platform, 13);
  assert.throws(() => new Bundle(raw.slice(0, -1)), /bundle_length_differs/); assert.throws(() => new Bundle(encode("PK\0")), /bundle_signature_invalid/); }

// New names of another length, and another inner name.
{ const model = new Model(new Bundle(person())), name = "mdl_chr_a-much-longer-name-00_body"; model.rename(name, CAB.replace("0011", "ffee")); const bundle = new Bundle(model.bundle.save()), assets = bundle.assets[0], row = assets.read(assets.objects.find(item => item.type === "AssetBundle"));
  assert.deepEqual([row.m_Name, row.m_Container[0].first, row.m_AssetBundleName, row.after, row.m_Container[0].second.asset.m_PathID], [name, name, name, 77, 101n]); assert.equal(bundle.nodes[0].path, CAB.replace("0011", "ffee")); assert.equal(new Model(bundle).bones.size, 5); }

// An outfit on a larger person is the larger outfit, and stays so after saving.
{ const small = person(), large = person({hips: 1.5, skirt: .15, cloth: .075}), model = new Model(new Bundle(small)), wearer = new Model(new Bundle(large)); shape(model, {kind: "body", donor: "x"}, wearer); const wanted = points(wearer); points(model).forEach((v, i) => near(v, wanted[i]));
  model.commit(); const saved = new Model(new Bundle(model.bundle.save())); points(saved).forEach((v, i) => near(v, wanted[i])); near(saved.meshes[0].renderer.m_AABB.m_Extent.x, 1.2); }

// Length, measures and sway: only the parts they name change, and a measure has a limit.
{ const model = new Model(new Bundle(person())), before = points((model.reset(), model)); shape(model, {kind: "body", length: {skirt: 1.4}, measure: {hip: 9}}); const after = points(model);
  near(after[1], before[1]); near(after[2], before[2] * 1.15); near(after[4], before[4]); near(before[9], .25); near(after[9], .1 + (.1 + .05) * 1.4 + .15 * (.2 + .05 * 1.4));
  model.swing({skirt: {soft: 1, range: 1}}); model.commit(); const saved = new Model(new Bundle(model.bundle.save())), row = saved.swings().get("skirt")[0].value; near(row.damping, .1); near(row.stiffness, .01); assert.deepEqual([row.limitInfo.axisX.x, row.limitInfo.axisX.y], [-20, 40]); shape(saved, {kind: "body"}); points(saved).forEach((v, i) => near(v, after[i])); }
{ const model = new Model(new Bundle(person())); shape(model, {kind: "body"}); model.commit(); assert.deepEqual(model.bundle.save(), new Bundle(person()).save()); } // No edit, no change.
assert.deepEqual(["LeftBackBow1_S", "FurisodeA2_S", "CenterBackHair1_S", "LeftHip1_S"].map(swingKind), ["ribbon", "sleeve", "hair", "other"]);

// ASTC: what the encoder writes, the decoder reads back closely; untouched blocks keep their bytes.
// The floor of 36 dB is for this artificial pattern; pictures of the game reach 41 to 51 dB.
for (const [block, width, height, least] of [[6, 100, 64, 36], [4, 64, 40, 36]]) {
  const pixels = new Uint8ClampedArray(width * height * 4); for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) pixels.set([x * 255 / width, y * 255 / height, 128 + 100 * Math.sin((x + y) / 9), y < 20 ? 255 : 90 + x], (y * width + x) * 4);
  const raw = new Uint8Array(Math.ceil(width / block) * Math.ceil(height / block) * 16), empty = pixels.map(v => v ^ 1); assert.equal(encodeChanges(raw, empty, pixels, width, height, block, block), raw.length / 16); const back = decodeImage(raw, width, height, block, block); let error = 0; pixels.forEach((v, i) => { error += (v - back[i]) ** 2; }); const quality = 10 * Math.log10(65025 * pixels.length / error); assert.ok(quality > least, `ASTC ${block}: ${quality}`);
  const changed = back.slice(), copy = raw.slice(); changed[0] ^= 64; assert.equal(encodeChanges(copy, back, changed, width, height, block, block), 1); assert.deepEqual(copy.subarray(16), raw.subarray(16)); if (process.argv[2]) writeFileSync(`${process.argv[2]}/astc${block}.bin`, raw); }
{ const flat = new Uint8Array(144).map((_, i) => [10, 200, 30, 255][i & 3]), out = new Uint8Array(16), back = new Uint8Array(144); encodeBlock(flat, 6, 6, out); decodeBlock(out, 6, 6, back); assert.deepEqual(back, flat); decodeBlock(new Uint8Array(16), 6, 6, back); assert.deepEqual([...back.subarray(0, 4)], [255, 0, 255, 255]); }

// Colours: the chosen cloth changes with its shades, skin and other colours stay.
{ const rule = colorRule({from: [240, 239, 248], to: [214, 40, 57], range: .08}), row = new Uint8ClampedArray([240, 239, 248, 255, 200, 198, 212, 9, 252, 219, 206, 255, 236, 160, 140, 255, 40, 80, 220, 255]), before = row.slice(); recolor(row, row, [rule]);
  assert.ok(row[0] > 200 && row[1] < 60 && row[4] < row[0] && row[4] > 150 && row[7] === 9); assert.deepEqual([...row.subarray(8)], [...before.subarray(8)]); const skin = before.slice(); recolor(skin, skin, [colorRule({from: [252, 219, 206], to: [120, 80, 60], range: .06})]); assert.ok(skin[8] < 160); }
for (const color of [[0, 0, 0], [255, 255, 255], [12, 200, 90]]) toRgb(...toLab(...color)).forEach((v, i) => near(v, color[i], 1.01));

// The game's shader text: both stages without the lines for desktop drivers and without the filling after the end.
{ const part = body => `#version 300 es\n#define UNITY_SUPPORTS_UNIFORM_LOCATION 1\n#if A\n#endif\n${body}\n`, wanted = part("x").replace("LOCATION 1", "LOCATION 0"); assert.deepEqual(stages(`#ifdef VERTEX\n${part("x")}#endif\n#ifdef FRAGMENT\n${part("y")}#endif\n\0\u00ff\u0001`), [wanted, wanted.replace("x\n", "y\n")]); }

assert.deepEqual(neededFiles({kind: "hair", asset: "a", donor: "b"}), {original: "mdl_chr_a_hair", donor: "mdl_chr_b_hair", thumb: "img_hair_thumb_a", otherThumb: "img_hair_thumb_b"});
{ const files = new Map([["mod.json", encode("{}")], ["한글.bundle", Uint8Array.from({length: 999}, (_, i) => i)]]), raw = writeZip(files); assert.deepEqual([...await readZip(raw)].map(([name, data]) => [name, [...data]]), [...files].map(([name, data]) => [name, [...data]])); await assert.rejects(readZip(raw.slice(0, 80)), /mod_invalid/); if (process.argv[2]) writeFileSync(`${process.argv[2]}/mod.zip`, raw); }
console.log("editor rules hold");
