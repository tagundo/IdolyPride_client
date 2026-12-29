// SPDX-License-Identifier: AGPL-3.0-or-later
// Reads a UnityFS asset bundle and changes values in place.
//
// The editor finds the bytes of a value through the type tree that the file itself carries, and writes a value of
// the same size there. Only an object that changes its size, such as a mesh from a 3D program, is written anew behind
// the others. Everything else keeps its bytes. This runs in the page of both apps, so neither needs a Python library.

const ALIGN = 0x4000, BLOCK = 0x20000, MAX_FILE = 256 * 1024 * 1024;
export const AT = Symbol("offset"), KIND = Symbol("kind");

// Names that Unity's type trees share, in the order of Unity's own table ("~" stands for a space).
const COMMON = (
  "AABB AnimationClip AnimationCurve AnimationState Array Base BitField bitset bool char ColorRGBA Component " +
  "data deque double dynamic_array FastPropertyName first float Font GameObject Generic~Mono GradientNEW GUID " +
  "GUIStyle int list long~long map Matrix4x4f MdFour MonoBehaviour MonoScript m_ByteSize m_Curve " +
  "m_EditorClassIdentifier m_EditorHideFlags m_Enabled m_ExtensionPtr m_GameObject m_Index m_IsArray m_IsStatic " +
  "m_MetaFlag m_Name m_ObjectHideFlags m_PrefabInternal m_PrefabParentObject m_Script m_StaticEditorFlags " +
  "m_Type m_Version Object pair PPtr<Component> PPtr<GameObject> PPtr<Material> PPtr<MonoBehaviour> " +
  "PPtr<MonoScript> PPtr<Object> PPtr<Prefab> PPtr<Sprite> PPtr<TextAsset> PPtr<Texture> PPtr<Texture2D> " +
  "PPtr<Transform> Prefab Quaternionf Rectf RectInt RectOffset second set short size SInt16 SInt32 SInt64 SInt8 " +
  "staticvector string TextAsset TextMesh Texture Texture2D Transform TypelessData UInt16 UInt32 UInt64 UInt8 " +
  "unsigned~int unsigned~long~long unsigned~short vector Vector2f Vector3f Vector4f m_ScriptingClassIdentifier " +
  "Gradient Type* int2_storage int3_storage BoundsInt m_CorrespondingSourceObject m_PrefabInstance " +
  "m_PrefabAsset FileSize Hash128 RenderingLayerMask fixed_array EntityId LoadableObjectId LoadableSceneId").split(" ").map(name => name.replaceAll("~", " "));

function need(condition, code) { if (!condition) throw new Error(code); }
const text = new TextDecoder("utf-8");

export function lz4Decode(source, size) {
  const out = new Uint8Array(size); let from = 0, to = 0;
  while (from < source.length) {
    const token = source[from++]; let count = token >> 4, more;
    if (count === 15) do { more = source[from++]; count += more; } while (more === 255);
    need(from + count <= source.length && to + count <= size, "bundle_block_invalid");
    out.set(source.subarray(from, from + count), to); from += count; to += count;
    if (from >= source.length) break;
    const back = source[from] | source[from + 1] << 8; from += 2; count = token & 15;
    if (count === 15) do { more = source[from++]; count += more; } while (more === 255);
    count += 4; need(back > 0 && back <= to && to + count <= size, "bundle_block_invalid");
    if (back >= count) { out.copyWithin(to, to - back, to - back + count); to += count; }
    else for (; count; count--, to++) out[to] = out[to - back];
  }
  need(to === size, "bundle_block_invalid");
  return out;
}

/** One LZ4 block, or null when it would not become smaller. */
export function lz4Encode(source) {
  const size = source.length, out = new Uint8Array(size), table = new Int32Array(1 << 15).fill(-1);
  let from = 0, start = 0, to = 0;
  const lengthBytes = count => { for (count -= 15; count >= 255; count -= 255) out[to++] = 255; out[to++] = count; };
  const literals = (end, match) => {
    const count = end - start;
    if (to + count + (count >> 7) + (match >> 7) + 16 > size) return false;
    out[to++] = Math.min(count, 15) << 4 | Math.min(match, 15); if (count >= 15) lengthBytes(count);
    out.set(source.subarray(start, end), to); to += count; return true;
  };
  while (from < size - 12) {
    const word = source[from] | source[from + 1] << 8 | source[from + 2] << 16 | source[from + 3] << 24;
    const slot = Math.imul(word, 2654435761) >>> 17, found = table[slot]; table[slot] = from;
    if (found < 0 || from - found > 65535 || source[found] !== source[from] || source[found + 1] !== source[from + 1]
        || source[found + 2] !== source[from + 2] || source[found + 3] !== source[from + 3]) {
      from += 1 + (from - start >> 6); continue; }
    let count = 4; while (from + count < size - 5 && source[found + count] === source[from + count]) count++;
    if (!literals(from, count - 4)) return null;
    out[to++] = from - found & 255; out[to++] = from - found >> 8; if (count - 4 >= 15) lengthBytes(count - 4);
    from += count; start = from;
  }
  return literals(size, 0) ? out.slice(0, to) : null;
}

class Reader {
  constructor(bytes, little = false) { this.bytes = bytes; this.view = new DataView(bytes.buffer, bytes.byteOffset, bytes.length); this.at = 0; this.little = little; }
  u8() { return this.view.getUint8(this.at++); }
  i16() { this.at += 2; return this.view.getInt16(this.at - 2, this.little); }
  u16() { this.at += 2; return this.view.getUint16(this.at - 2, this.little); }
  i32() { this.at += 4; return this.view.getInt32(this.at - 4, this.little); }
  u32() { this.at += 4; return this.view.getUint32(this.at - 4, this.little); }
  i64() { this.at += 8; return this.view.getBigInt64(this.at - 8, this.little); }
  size() { const value = Number(this.i64()); need(value >= 0 && value <= MAX_FILE, "bundle_size_invalid"); return value; }
  zero() { const end = this.bytes.indexOf(0, this.at); need(end >= 0, "bundle_text_invalid"); const value = text.decode(this.bytes.subarray(this.at, end)); this.at = end + 1; return value; }
  align(step) { this.at += -this.at & step - 1; }
}

const NUMBERS = {
  SInt8: [1, "Int8"], UInt8: [1, "Uint8"], char: [1, "Uint8"], bool: [1, "Uint8"], SInt16: [2, "Int16"], short: [2, "Int16"],
  UInt16: [2, "Uint16"], "unsigned short": [2, "Uint16"], SInt32: [4, "Int32"], int: [4, "Int32"], UInt32: [4, "Uint32"],
  "unsigned int": [4, "Uint32"], "Type*": [4, "Uint32"], SInt64: [8, "BigInt64"], "long long": [8, "BigInt64"],
  UInt64: [8, "BigUint64"], "unsigned long long": [8, "BigUint64"], FileSize: [8, "BigUint64"], float: [4, "Float32"], double: [8, "Float64"],
};

/** A serialized file of the bundle: its objects and their type trees. */
class Assets {
  constructor(bytes) {
    this.bytes = bytes; const head = new Reader(bytes); head.at = 8; const version = head.u32(); head.at = 16;
    need(version === 22 && head.u8() === 0, "assets_version_unsupported"); head.at = 20; head.u32(); head.size();
    const data = head.size(); head.i64();
    const reader = new Reader(bytes, true); reader.at = head.at; this.unity = reader.zero(); this.platformAt = reader.at;
    this.platform = reader.i32(); need(reader.u8() === 1, "assets_type_tree_missing");
    this.typesAt = reader.at; const types = this.types = Array.from({length: reader.i32()}, () => this.#type(reader)); this.countAt = reader.at; const count = reader.i32();
    this.objects = Array.from({length: count}, () => {
      reader.align(4); const id = reader.i64(), row = reader.at, start = data + reader.size(), size = reader.u32(), number = reader.i32(), type = types[number];
      need(type && start + size <= bytes.length, "assets_object_invalid");
      return {id, row, start, size, tree: type.tree, type: type.tree.type, number};
    });
    this.scriptsAt = reader.at; this.scripts = Array.from({length: reader.i32()}, () => { const file = reader.i32(); reader.align(4); return {file, id: reader.i64()}; }); this.filesAt = reader.at;
    this.files = Array.from({length: reader.i32()}, () => { reader.zero(); reader.at += 20; return reader.zero(); }); // Other files that objects name by their number, from 1.
    this.first = data;
    this.byId = new Map(this.objects.map(row => [row.id, row])); this.view = new DataView(bytes.buffer, bytes.byteOffset, bytes.length);
  }

  #type(reader) {
    const from = reader.at, kind = reader.i32(); reader.u8(); const script = reader.i16(); if (kind === 114) reader.at += 16; reader.at += 16;
    const count = reader.i32(), size = reader.i32(), rows = reader.at, strings = rows + count * 32;
    need(count > 0 && count < 65536 && strings + size <= this.bytes.length, "assets_type_tree_invalid");
    const name = offset => {
      if (offset >>> 31) return common(offset & 0x7fffffff);
      const end = this.bytes.indexOf(0, strings + offset); return text.decode(this.bytes.subarray(strings + offset, end)); };
    const path = []; let root;
    for (let index = 0; index < count; index++) {
      reader.at = rows + index * 32 + 2; const level = reader.u8(); reader.u8();
      const type = name(reader.u32()), label = name(reader.u32()); reader.i32(); reader.i32(); const flags = reader.i32();
      const node = {type, name: label, align: (flags & ALIGN) !== 0, children: []};
      if (level) path[level - 1].children.push(node); else root = node;
      path[level] = node; path.length = level + 1;
    }
    reader.at = strings + size; const others = reader.i32(); reader.at += 4 * others;
    return {tree: root, kind, script, from, to: reader.at};
  }

  /** The values of an object. ``set`` and ``bytes`` reach the same place in the file again. */
  read(object) {
    const reader = new Reader(this.bytes, true); reader.at = object.start; const start = object.start;
    const align = () => { reader.at += -(reader.at - start) & 3; };
    const value = node => {
      const number = NUMBERS[node.type]; let result;
      if (number) { result = this.view["get" + number[1]](reader.at, true); reader.at += number[0]; }
      else if (node.type === "string") { const size = reader.i32(); result = text.decode(this.bytes.subarray(reader.at, reader.at += size)); if (node.children[0].align || node.align) align(); return result; }
      else if (node.type === "TypelessData") { const size = reader.i32(); result = this.bytes.subarray(reader.at, reader.at += size); if (node.align) align(); return result; }
      else if (node.children[0]?.type === "Array") {
        const array = node.children[0], item = array.children[1], size = reader.i32(), fixed = NUMBERS[item.type];
        need(size >= 0 && size <= object.size, "assets_array_invalid");
        if (fixed && fixed[0] === 1) result = this.bytes.subarray(reader.at, reader.at += size);
        else { const at = reader.at; result = []; for (let index = 0; index < size; index++) result.push(value(item)); result[AT] = at; result[KIND] = fixed; }
        if (array.align || node.align) align(); return result;
      } else { result = {[AT]: {}, [KIND]: {}}; for (const child of node.children) { result[AT][child.name] = reader.at; result[KIND][child.name] = NUMBERS[child.type]; result[child.name] = value(child); } }
      if (node.align) align();
      return result;
    };
    const result = value(object.tree); need(reader.at - start <= object.size, "assets_object_invalid"); return result;
  }

  /** Writes a number where ``read`` found it: a field of a structure or an element of an array. */
  set(owner, key, number) {
    const list = Array.isArray(owner), kind = list ? owner[KIND] : owner[KIND][key]; need(kind, "assets_field_not_a_number");
    this.view["set" + kind[1]](list ? owner[AT] + key * kind[0] : owner[AT][key], number, true); owner[key] = number;
  }
}

Object.assign(Assets.prototype, {
  /** Gives texts of an object new values of any length: ``[owner, key, text]``. The object moves to the end of the file,
   *  so values that were read before must be read again. */
  setTexts(object, changes) {
    const parts = []; let from = object.start; const end = object.start + object.size;
    for (const [at, value] of changes.map(([owner, key, value]) => [owner[AT][key], value]).sort((a, b) => a[0] - b[0])) {
      const old = 4 + this.view.getInt32(at, true), raw = new TextEncoder().encode(value), next = new Uint8Array(4 + raw.length + (-raw.length & 3));
      new DataView(next.buffer).setInt32(0, raw.length, true); next.set(raw, 4); parts.push(this.bytes.subarray(from, at), next); from = at + old + (-old & 3);
    }
    parts.push(this.bytes.subarray(from, end)); const raw = new Uint8Array(parts.reduce((sum, part) => sum + part.length, 0)); let to = 0; for (const part of parts) { raw.set(part, to); to += part.length; } this.replace(object, raw);
  },

  /** The file with more objects, as new bytes. ``rows``: {id, type: number of a type, raw}; ``types``: [bytes of a type from another
   *  file, {file, id} of its script]. The numbers of new types follow those of the old ones. The game searches the list of objects by halves,
   *  so it has to stay sorted by their ids. */
  add(rows, types = []) {
    const old = this.bytes, first = this.first, number = value => { const out = new Uint8Array(4); new DataView(out.buffer).setInt32(0, value, true); return out; }, pad = at => new Uint8Array(-at & 3), parts = []; let at = 0; const put = (...list) => { for (const raw of list) { parts.push(raw); at += raw.length; } };
    const blobs = types.map(([raw], i) => { const out = raw.slice(); new DataView(out.buffer).setInt16(5, this.scripts.length + i, true); return out; }); need(this.objects.length, "assets_object_invalid");
    put(old.subarray(0, this.typesAt), number(this.types.length + types.length), old.subarray(this.typesAt + 4, this.countAt), ...blobs, number(this.objects.length + rows.length)); const places = [], known = this.objects.length;
    for (const [i, row] of [...this.objects, ...rows].map((row, i) => [i, row]).sort(([, a], [, b]) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0)) { put(pad(at)); const out = new Uint8Array(24), view = new DataView(out.buffer); view.setBigInt64(0, row.id, true); view.setInt32(20, row.number ?? row.type, true); places.push([row, at, i - known]); put(out); }
    put(number(this.scripts.length + types.length)); for (const {file, id} of [...this.scripts, ...types.map(([, script]) => script)]) { put(number(file), pad(at)); const out = new Uint8Array(8); new DataView(out.buffer).setBigInt64(0, id, true); put(out); }
    const metadata = new DataView(old.buffer, old.byteOffset).getUint32(20), end = 48 + metadata; need(end >= this.filesAt && end <= first, "assets_metadata_invalid"); put(old.subarray(this.filesAt, end)); const size = at - 48; put(new Uint8Array(-at & 15)); const start = at; put(old.subarray(first));
    const starts = rows.map(({raw}) => { put(new Uint8Array(-at & 15)); const here = at - start; put(raw); return here; }), out = new Uint8Array(at); let to = 0; for (const raw of parts) { out.set(raw, to); to += raw.length; }
    const view = new DataView(out.buffer); view.setUint32(20, size); view.setBigInt64(24, BigInt(at)); view.setBigInt64(32, BigInt(start)); places.forEach(([row, place, fresh]) => { view.setBigInt64(place + 8, BigInt(fresh < 0 ? row.start - first : starts[fresh]), true); view.setUint32(place + 16, fresh < 0 ? row.size : row.raw.length, true); }); return out;
  },

  /** Other bytes for an object, at the end of the file. */
  replace(object, raw) {
    const size = raw.length, start = this.bytes.length + (-this.bytes.length & 15), bytes = new Uint8Array(start + size); bytes.set(this.bytes); bytes.set(raw, start); bytes.fill(0, object.start, object.start + object.size); // The old place packs to nothing.
    this.bytes = bytes; this.view = new DataView(bytes.buffer); object.start = start; object.size = size;
    this.view.setBigInt64(object.row, BigInt(start - this.first), true); this.view.setUint32(object.row + 8, size, true); this.view.setBigInt64(24, BigInt(bytes.length));
  },

  /** The bytes of an object with other values: the way back from ``read``. Arrays may have any length. */
  pack(object, value) {
    let bytes = new Uint8Array((object.size ?? 0) + 65536), view = new DataView(bytes.buffer), at = 0;
    const room = count => { if (at + count <= bytes.length) return; const next = new Uint8Array(Math.max(bytes.length * 2, at + count)); next.set(bytes); bytes = next; view = new DataView(bytes.buffer); };
    const align = () => { room(4); at += -at & 3; }, count = size => { room(4 + size); view.setInt32(at, size, true); at += 4; }, raw = data => { count(data.length); bytes.set(data, at); at += data.length; };
    const write = (node, item) => {
      const number = NUMBERS[node.type]; if (number) { room(8); view["set" + number[1]](at, item, true); at += number[0]; }
      else if (node.type === "string") { raw(new TextEncoder().encode(item)); if (node.children[0].align || node.align) align(); return; }
      else if (node.type === "TypelessData") { raw(item); if (node.align) align(); return; }
      else if (node.children[0]?.type === "Array") { const array = node.children[0], kind = array.children[1]; if (NUMBERS[kind.type]?.[0] === 1) raw(item); else { count(0); view.setInt32(at - 4, item.length, true); for (const row of item) write(kind, row); } if (array.align || node.align) align(); return; }
      else for (const child of node.children) { need(child.name in item, "assets_field_missing"); write(child, item[child.name]); }
      if (node.align) align();
    };
    write(object.tree, value); return bytes.slice(0, at);
  },
});

let offsets;
function common(offset) {
  if (!offsets) { offsets = new Map(); let at = 0; for (const name of COMMON) { offsets.set(at, name); at += name.length + 1; } }
  need(offsets.has(offset), "assets_type_name_unknown"); return offsets.get(offset);
}

export class Bundle {
  constructor(bytes) {
    const reader = new Reader(bytes); need(bytes.length <= MAX_FILE && reader.zero() === "UnityFS", "bundle_signature_invalid");
    this.version = reader.u32(); need(this.version >= 6 && this.version <= 8, "bundle_version_unsupported"); this.player = reader.zero(); this.engine = reader.zero();
    need(reader.size() === bytes.length, "bundle_length_differs"); const packed = reader.u32(), size = reader.u32(); this.flags = reader.u32();
    need((this.flags & 0x80) === 0 && (this.flags & 0x40) !== 0, "bundle_layout_unsupported"); if (this.version >= 7) reader.align(16);
    const unpack = (raw, method, length) => method === 0 ? raw : method === 2 || method === 3 ? lz4Decode(raw, length) : need(false, "bundle_compression_unsupported");
    const info = new Reader(unpack(bytes.subarray(reader.at, reader.at += packed), this.flags & 63, size)); if (this.flags & 0x200) reader.align(16);
    info.at = 16; const blocks = Array.from({length: info.i32()}, () => [info.u32(), info.u32(), info.u16()]);
    this.nodes = Array.from({length: info.i32()}, () => ({offset: info.size(), size: info.size(), flags: info.u32(), path: info.zero()}));
    const total = blocks.reduce((sum, block) => sum + block[0], 0); need(total <= MAX_FILE, "bundle_size_invalid"); this.data = new Uint8Array(total); let to = 0;
    for (const [length, stored, flags] of blocks) { this.data.set(unpack(bytes.subarray(reader.at, reader.at += stored), flags & 63, length), to); to += length; }
    for (const node of this.nodes) { need(node.offset + node.size <= total, "bundle_node_invalid"); node.bytes = this.data.subarray(node.offset, node.offset + node.size); }
    this.assets = this.nodes.filter(node => node.flags & 4).map(node => node.assets = new Assets(node.bytes));
  }

  /** The bytes behind a ``m_StreamData``, in the bundle's own resource file. */
  stream(row) {
    const name = row.path.split("/").pop(), node = this.nodes.find(item => item.path === name); need(node, "bundle_stream_missing");
    const start = Number(row.offset); need(start + row.size <= node.size, "bundle_stream_invalid"); return node.bytes.subarray(start, start + row.size);
  }

  /** The name under which the game looks for the file. The objects inside keep theirs: some refer to each other by it. */
  rename(name, cab) {
    const {assets} = this.nodes.find(node => node.assets), object = assets.objects.find(row => row.type === "AssetBundle"), value = assets.read(object); if (value.m_Container.length !== 1) throw new Error("model_container_unsupported");
    assets.setTexts(object, [[value, "m_Name", name], [value.m_Container[0], "first", name], [value, "m_AssetBundleName", name]]); if (cab) this.setCab(cab);
  }

  /** Another inner name of the same length: Unity refuses to open two bundles whose files have equal names. */
  setCab(name) {
    const old = this.nodes.find(node => node.assets).path; need(old.length === name.length, "bundle_name_invalid"); const from = new TextEncoder().encode(old), to = new TextEncoder().encode(name);
    for (const {assets} of this.nodes) if (assets) for (let at = assets.bytes.indexOf(from[0]); at >= 0; at = assets.bytes.indexOf(from[0], at + 1)) if (from.every((byte, i) => assets.bytes[at + i] === byte)) assets.bytes.set(to, at);
    for (const node of this.nodes) node.path = node.path.replace(old, name);
  }

  /** The changed bundle, for ``platform`` when given (13 Android, 9 iOS). */
  save(platform) {
    need(platform === undefined || platform === 13 || platform === 9, "bundle_platform_invalid");
    let end = 0; const nodes = this.nodes.map(node => { const bytes = node.assets ? node.assets.bytes : node.bytes, offset = end; end += bytes.length + (-bytes.length & 15); return {...node, bytes, offset, size: bytes.length}; });
    const data = new Uint8Array(end); for (const node of nodes) { data.set(node.bytes, node.offset); if (node.assets && platform !== undefined) new DataView(data.buffer).setInt32(node.offset + node.assets.platformAt, platform, true); }
    const blocks = [], names = nodes.map(node => new TextEncoder().encode(node.path + "\0")); let stored = 0;
    for (let at = 0; at < data.length; at += BLOCK) { const raw = data.subarray(at, at + BLOCK), packed = lz4Encode(raw); blocks.push([raw.length, packed ?? raw, packed ? 3 : 0]); stored += (packed ?? raw).length; }
    const info = new Uint8Array(16 + 4 + blocks.length * 10 + 4 + names.reduce((sum, name) => sum + 20 + name.length, 0)), view = new DataView(info.buffer); let at = 16;
    view.setInt32(at, blocks.length); at += 4; for (const [length, raw, flags] of blocks) { view.setUint32(at, length); view.setUint32(at + 4, raw.length); view.setUint16(at + 8, flags); at += 10; }
    view.setInt32(at, nodes.length); at += 4;
    nodes.forEach((node, index) => { view.setBigInt64(at, BigInt(node.offset)); view.setBigInt64(at + 8, BigInt(node.size)); view.setUint32(at + 16, node.flags); info.set(names[index], at + 20); at += 20 + names[index].length; });
    const small = lz4Encode(info), index = small ?? info, flags = this.flags & ~63 | (small ? 3 : 0), title = new TextEncoder().encode(`UnityFS\0\0\0\0${String.fromCharCode(this.version)}${this.player}\0${this.engine}\0`);
    const pad = value => value + (-value & 15); let from = title.length + 20; if (this.version >= 7) from = pad(from); let first = from + index.length; if (flags & 0x200) first = pad(first);
    const out = new Uint8Array(first + stored), head = new DataView(out.buffer); out.set(title); at = title.length;
    head.setBigInt64(at, BigInt(out.length)); head.setUint32(at + 8, index.length); head.setUint32(at + 12, info.length); head.setUint32(at + 16, flags); out.set(index, from);
    at = first; for (const [, raw] of blocks) { out.set(raw, at); at += raw.length; }
    return out;
  }
}
