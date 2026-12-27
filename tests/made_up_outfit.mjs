// SPDX-License-Identifier: AGPL-3.0-or-later
// A made-up outfit in a bundle of Unity's form, for the tests of the editor. No game file is needed.
// ---- A bundle writer for the test: objects from descriptions of their types ----
const f = (type, name, value, children) => ({type, name, value, children});
const text = (name, value) => ({type: "string", name, value}), pointer = (name, id) => f("PPtr<Object>", name, null, [f("int", "m_FileID", 0), f("SInt64", "m_PathID", BigInt(id))]);
const vector = (name, x, y, z) => f("Vector3f", name, null, [f("float", "x", x), f("float", "y", y), f("float", "z", z)]);
const list = (name, items, sample) => ({type: "vector", name, items, sample: items[0] ?? sample});
class Writer { constructor() { this.parts = []; this.size = 0; } raw(bytes) { this.parts.push(bytes); this.size += bytes.length; } number(kind, value, little = true) { const view = new DataView(new ArrayBuffer({Int8: 1, Uint8: 1, Int16: 2, Uint16: 2, Int32: 4, Uint32: 4, Float32: 4, BigInt64: 8}[kind])); view["set" + kind](0, value, little); this.raw(new Uint8Array(view.buffer)); }
  align(step) { if (this.size % step) this.raw(new Uint8Array(step - this.size % step)); } bytes() { const out = new Uint8Array(this.size); let at = 0; for (const part of this.parts) { out.set(part, at); at += part.length; } return out; } }
export const encode = value => new TextEncoder().encode(value);
const KIND = {int: "Int32", "unsigned int": "Uint32", SInt64: "BigInt64", float: "Float32", UInt8: "Uint8"};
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
export const CAB = "CAB-00112233445566778899aabbccddeeff";

// A stick figure: pelvis, spine, head, and a skirt of two bones, with one point of cloth for each bone.
export function person({hips = 1, skirt = .1, cloth = .05, name = "mdl_chr_aa-idol-00_body"} = {}) {
  const bones = [["root", 0, [0, 0, 0]], ["Pelvis", 1, [0, hips, 0]], ["Head", 2, [0, hips / 2, 0]], ["LeftFrontSkirt1_S", 2, [skirt, 0, 0]], ["LeftFrontSkirt2_S", 4, [skirt, 0, 0]]], world = [[0, 0, 0], [0, hips, 0], [0, hips * 1.5, 0], [skirt, hips, 0], [2 * skirt, hips, 0]];
  const objects = []; bones.forEach(([bone, parent, p], i) => { objects.push({id: 101 + i, tree: f("GameObject", "Base", null, [text("m_Name", i ? bone : name)])}, {id: i + 1, tree: f("Transform", "Base", null, [pointer("m_GameObject", 101 + i), f("Quaternionf", "m_LocalRotation", null, [f("float", "x", 0), f("float", "y", 0), f("float", "z", 0), f("float", "w", 1)]), vector("m_LocalPosition", ...p), vector("m_LocalScale", 1, 1, 1), pointer("m_Father", parent)])}); });
  const count = 4, vertices = new DataView(new ArrayBuffer(count * 32)); [1, 2, 3, 4].forEach((bone, i) => { const p = world[bone]; [p[0] + (bone > 2 ? cloth : 0), p[1], p[2] + (bone === 1 ? cloth : 0), 0, 0, 1].forEach((v, k) => vertices.setFloat32(i * 32 + k * 4, v, true)); vertices.setFloat32(i * 32 + 24, i / 4, true); vertices.setUint32(i * 32 + 28, i, true); });
  const channel = (offset, format, dimension) => f("ChannelInfo", "data", null, [f("UInt8", "stream", 0), f("UInt8", "offset", offset), f("UInt8", "format", format), f("UInt8", "dimension", dimension)]), none = channel(0, 0, 0), channels = Array(14).fill(none); channels[0] = channel(0, 0, 3); channels[1] = channel(12, 0, 3); channels[4] = channel(24, 0, 1); channels[13] = channel(28, 10, 1);
  const cells = [0, 1, 2, 3].flatMap(r => [0, 1, 2, 3].map(c => [r, c])), bind = i => f("Matrix4x4f", "data", null, cells.map(([r, c]) => f("float", `e${r}${c}`, r === c ? 1 : c === 3 ? -world[i][r] : 0)));
  const shapes = f("BlendShapeData", "m_Shapes", null, [list("channels", [], f("int", "data", 0))]), box = [vector("m_Center", 0, 1, 0), vector("m_Extent", 1, 1, 1)];
  objects.push({id: 201, tree: f("Mesh", "Base", null, [text("m_Name", "Geo_Body"), list("m_SubMeshes", [f("SubMesh", "data", null, [f("unsigned int", "firstByte", 0), f("unsigned int", "indexCount", 3), f("unsigned int", "baseVertex", 0), f("unsigned int", "firstVertex", 0), f("unsigned int", "vertexCount", count), f("AABB", "localAABB", null, box)])]), shapes, list("m_BindPose", [1, 2, 3, 4].map(bind)), list("m_BonesAABB", [1, 2, 3, 4].map(() => f("MinMaxAABB", "data", null, [vector("m_Min", 0, 0, 0), vector("m_Max", 0, 0, 0)]))), f("AABB", "m_LocalAABB", null, box), f("int", "m_IndexFormat", 0), list("m_IndexBuffer", [0, 0, 1, 0, 2, 0].map(v => f("UInt8", "data", v))), f("VertexData", "m_VertexData", null, [f("unsigned int", "m_VertexCount", count), list("m_Channels", channels), {type: "TypelessData", name: "m_DataSize", value: new Uint8Array(vertices.buffer)}])])},
    {id: 202, tree: f("SkinnedMeshRenderer", "Base", null, [pointer("m_GameObject", 110), pointer("m_Mesh", 201), list("m_Materials", [pointer("data", 0)]), list("m_Bones", [2, 3, 4, 5].map(id => pointer("data", id))), f("AABB", "m_AABB", null, box)])},
    {id: 203, tree: f("MonoScript", "Base", null, [text("m_ClassName", "ActorSwingDynamicBone")])},
    {id: 204, tree: f("MonoBehaviour", "Base", null, [pointer("m_GameObject", 104), pointer("m_Script", 203), f("float", "damping", .4), f("float", "stiffness", .04), f("LimitInfo", "limitInfo", null, ["axisX", "axisY", "axisZ"].map(axis => f("Vector2f", axis, null, [f("float", "x", -10), f("float", "y", 20)])))])},
    {id: 206, tree: f("MonoBehaviour", "Base", null, [pointer("m_GameObject", 105), pointer("m_Script", 203), f("float", "damping", .4), f("float", "stiffness", .04), f("LimitInfo", "limitInfo", null, ["axisX", "axisY", "axisZ"].map(axis => f("Vector2f", axis, null, [f("float", "x", -10), f("float", "y", 20)])))])},
    {id: 205, tree: f("AssetBundle", "Base", null, [text("m_Name", name), list("m_Container", [f("pair", "data", null, [text("first", name), f("AssetInfo", "second", null, [pointer("asset", 101)])])]), text("m_AssetBundleName", name), f("int", "after", 77)])});
  return makeBundle(objects);
}
