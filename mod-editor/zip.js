// SPDX-License-Identifier: AGPL-3.0-or-later
// ZIP files without compression, and reading of packed ones: the bundles inside are packed already.
const TABLE = Uint32Array.from({length: 256}, (_, n) => { for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ n >>> 1 : n >>> 1; return n; });
const crc = raw => { let c = -1; for (let i = 0; i < raw.length; i++) c = TABLE[(c ^ raw[i]) & 255] ^ c >>> 8; return ~c >>> 0; };
const encode = text => new TextEncoder().encode(text);

/** ``files``: name to bytes. */
export function writeZip(files) {
  const rows = [...files].map(([name, raw]) => ({name: encode(name), raw, crc: crc(raw)})); const size = rows.reduce((sum, row) => sum + 76 + row.name.length * 2 + row.raw.length, 22), out = new Uint8Array(size), view = new DataView(out.buffer); let at = 0;
  for (const row of rows) { row.at = at; view.setUint32(at, 0x04034b50, true); view.setUint16(at + 4, 20, true); view.setUint16(at + 6, 0x800, true); view.setUint16(at + 12, 33, true); view.setUint32(at + 14, row.crc, true); view.setUint32(at + 18, row.raw.length, true); view.setUint32(at + 22, row.raw.length, true); view.setUint16(at + 26, row.name.length, true); out.set(row.name, at + 30); out.set(row.raw, at + 30 + row.name.length); at += 30 + row.name.length + row.raw.length; }
  const start = at; for (const row of rows) { view.setUint32(at, 0x02014b50, true); view.setUint16(at + 4, 20, true); view.setUint16(at + 6, 20, true); view.setUint16(at + 8, 0x800, true); view.setUint16(at + 14, 33, true); view.setUint32(at + 16, row.crc, true); view.setUint32(at + 20, row.raw.length, true); view.setUint32(at + 24, row.raw.length, true); view.setUint16(at + 28, row.name.length, true); view.setUint32(at + 42, row.at, true); out.set(row.name, at + 46); at += 46 + row.name.length; }
  view.setUint32(at, 0x06054b50, true); view.setUint16(at + 8, rows.length, true); view.setUint16(at + 10, rows.length, true); view.setUint32(at + 12, at - start, true); view.setUint32(at + 16, start, true); return out;
}

export async function readZip(raw) {
  const bad = () => { throw new Error("mod_invalid"); }, view = new DataView(raw.buffer, raw.byteOffset, raw.length); let end = raw.length - 22; while (end >= 0 && view.getUint32(end, true) !== 0x06054b50) end--; if (end < 0) bad();
  const files = new Map(), count = view.getUint16(end + 10, true); let at = view.getUint32(end + 16, true); if (count > 256) bad(); // A mod holds a few files; a backup of them all holds one ZIP for each mod.
  for (let i = 0; i < count; i++) { if (view.getUint32(at, true) !== 0x02014b50) bad(); const method = view.getUint16(at + 10, true), packed = view.getUint32(at + 20, true), size = view.getUint32(at + 24, true), name = new TextDecoder().decode(raw.subarray(at + 46, at + 46 + view.getUint16(at + 28, true))), local = view.getUint32(at + 42, true);
    const from = local + 30 + view.getUint16(local + 26, true) + view.getUint16(local + 28, true), data = raw.subarray(from, from + packed); if (size > 64 * 1024 * 1024 || data.length !== packed) bad();
    if (method === 0) files.set(name, data); else if (method === 8) { const out = new Uint8Array(await new Response(new Blob([data]).stream().pipeThrough(new DecompressionStream("deflate-raw"))).arrayBuffer()); if (out.length !== size) bad(); files.set(name, out); } else bad();
    at += 46 + view.getUint16(at + 28, true) + view.getUint16(at + 30, true) + view.getUint16(at + 32, true); }
  return files;
}
