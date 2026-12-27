// SPDX-License-Identifier: AGPL-3.0-or-later
// PNG files with every value kept. A canvas would lose the colours below transparent places.

const TABLE = Uint32Array.from({length: 256}, (_, n) => { for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ n >>> 1 : n >>> 1; return n; });
const crc = data => { let c = ~0; for (const byte of data) c = TABLE[(c ^ byte) & 255] ^ c >>> 8; return ~c >>> 0; };
const adler = data => { let a = 1, b = 0; for (let i = 0; i < data.length;) { for (const end = Math.min(data.length, i + 3800); i < end; i++) { a += data[i]; b += a; } a %= 65521; b %= 65521; } return (b << 16 | a) >>> 0; };

/** The data in a zlib stream: packed where the page can do that (since iOS 16.4), otherwise as it is. */
async function deflate(data) {
  if (typeof CompressionStream !== "undefined") return new Uint8Array(await new Response(new Blob([data]).stream().pipeThrough(new CompressionStream("deflate"))).arrayBuffer());
  const count = Math.max(1, Math.ceil(data.length / 65535)), out = new Uint8Array(6 + data.length + count * 5), view = new DataView(out.buffer); out.set([0x78, 1]); let to = 2;
  for (let i = 0; i < count; i++) { const part = data.subarray(i * 65535, (i + 1) * 65535); out[to] = i === count - 1 ? 1 : 0; view.setUint16(to + 1, part.length, true); view.setUint16(to + 3, ~part.length & 65535, true); out.set(part, to + 5); to += 5 + part.length; } view.setUint32(to, adler(data)); return out;
}

/** ``pixels``: RGBA, four bytes each, from the top. */
export async function encodePng(pixels, width, height) {
  const rows = new Uint8Array(height * (width * 4 + 1)); for (let y = 0; y < height; y++) { const at = y * (width * 4 + 1), from = y * width * 4; rows[at] = 1; for (let x = 0; x < width * 4; x++) rows[at + 1 + x] = pixels[from + x] - (x < 4 ? 0 : pixels[from + x - 4]); }
  const head = new Uint8Array(13), view = new DataView(head.buffer); view.setUint32(0, width); view.setUint32(4, height); head.set([8, 6, 0, 0, 0], 8);
  const chunks = [["IHDR", head], ["IDAT", await deflate(rows)], ["IEND", new Uint8Array(0)]], out = new Uint8Array(8 + chunks.reduce((sum, [, data]) => sum + 12 + data.length, 0)), all = new DataView(out.buffer); out.set([137, 80, 78, 71, 13, 10, 26, 10]); let to = 8;
  for (const [name, data] of chunks) { all.setUint32(to, data.length); out.set([...name].map(c => c.charCodeAt(0)), to + 4); out.set(data, to + 8); all.setUint32(to + 8 + data.length, crc(out.subarray(to + 4, to + 8 + data.length))); to += 12 + data.length; } return out;
}

/** What a zlib stream holds. The page needs the answer at once, and older systems have no function for it. */
const broken = () => { throw new Error("file_invalid"); };
export function inflate(source, size) {
  const out = new Uint8Array(size), LENGTH = [3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258], BACK = [1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769, 1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577]; let from = 2, held = 0, count = 0, to = 0, done = false;
  const bits = n => { while (count < n) { if (from >= source.length) broken(); held |= source[from++] << count; count += 8; } const value = held & (1 << n) - 1; held >>>= n; count -= n; return value; };
  const tree = lengths => { const counts = new Uint16Array(16), next = new Uint16Array(16), symbols = []; for (const n of lengths) counts[n]++; counts[0] = 0; for (let n = 1; n < 16; n++) next[n] = next[n - 1] + counts[n - 1]; lengths.forEach((n, symbol) => { if (n) symbols[next[n]++] = symbol; }); return {counts, symbols}; };
  const symbol = ({counts, symbols}) => { let code = 0, first = 0, index = 0; for (let n = 1; n < 16; n++) { code |= bits(1); if (code - first < counts[n]) return symbols[index + code - first]; index += counts[n]; first = first + counts[n] << 1; code <<= 1; } return broken(); };
  while (!done) { done = bits(1) === 1; const kind = bits(2); if (kind === 0) { held = count = 0; const n = source[from] | source[from + 1] << 8; from += 4; if (from + n > source.length || to + n > size) broken(); out.set(source.subarray(from, from + n), to); from += n; to += n; continue; } if (kind === 3) broken(); let codes, backs;
    if (kind === 1) { codes = tree(Array.from({length: 288}, (_, i) => i < 144 ? 8 : i < 256 ? 9 : i < 280 ? 7 : 8)); backs = tree(new Array(30).fill(5)); }
    else { const a = bits(5) + 257, b = bits(5) + 1, c = bits(4) + 4, short = new Array(19).fill(0); for (let i = 0; i < c; i++) short[[16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15][i]] = bits(3); const first = tree(short), all = []; while (all.length < a + b) { const s = symbol(first); if (s < 16) all.push(s); else { const value = s === 16 ? all.at(-1) : 0; for (let n = s === 16 ? 3 + bits(2) : s === 17 ? 3 + bits(3) : 11 + bits(7); n; n--) all.push(value); } } codes = tree(all.slice(0, a)); backs = tree(all.slice(a, a + b)); }
    for (;;) { const s = symbol(codes); if (s === 256) break; if (s < 256) { if (to >= size) broken(); out[to++] = s; continue; } const l = s - 257, n = LENGTH[l] + (l < 8 || l === 28 ? 0 : bits((l >> 2) - 1)), d = symbol(backs), back = BACK[d] + (d < 4 ? 0 : bits((d >> 1) - 1)); if (back > to || to + n > size) broken(); for (let i = 0; i < n; i++, to++) out[to] = out[to - back]; } }
  if (to !== size) broken(); return out;
}

/** The exact values of a PNG with 8 bits a colour, from the top: {pixels, width, height, alpha}. Null for other kinds. */
export function decodePng(data) {
  const view = new DataView(data.buffer, data.byteOffset, data.length); if (data.length < 45 || view.getUint32(0) !== 0x89504e47) return null; const width = view.getUint32(16), height = view.getUint32(20), [depth, kind, , , woven] = data.subarray(24, 29); if (depth !== 8 || kind !== 6 && kind !== 2 || woven || width * height > 1 << 26) return null;
  const parts = []; for (let at = 8; at + 12 <= data.length;) { const size = view.getUint32(at), name = view.getUint32(at + 4); if (at + 12 + size > data.length) broken(); if (name === 0x49444154) parts.push(data.subarray(at + 8, at + 8 + size)); if (name === 0x49454e44) break; at += 12 + size; }
  const packed = new Uint8Array(parts.reduce((sum, part) => sum + part.length, 0)); let to = 0; for (const part of parts) { packed.set(part, to); to += part.length; } const wide = kind === 6 ? 4 : 3, line = width * wide, raw = inflate(packed, height * (line + 1)), pixels = new Uint8ClampedArray(width * height * 4); let last = new Uint8Array(line);
  for (let y = 0; y < height; y++) { const way = raw[y * (line + 1)], now = raw.subarray(y * (line + 1) + 1, (y + 1) * (line + 1)); for (let x = 0; x < line; x++) { const a = x < wide ? 0 : now[x - wide], b = last[x], c = x < wide ? 0 : last[x - wide]; let add = 0; if (way === 1) add = a; else if (way === 2) add = b; else if (way === 3) add = a + b >> 1; else if (way === 4) { const p = a + b - c, d = Math.abs(p - a), e = Math.abs(p - b), f = Math.abs(p - c); add = d <= e && d <= f ? a : e <= f ? b : c; } now[x] += add; }
    for (let x = 0; x < width; x++) { for (let k = 0; k < 3; k++) pixels[(y * width + x) * 4 + k] = now[x * wide + k]; pixels[(y * width + x) * 4 + 3] = wide === 4 ? now[x * 4 + 3] : 255; } last = now; }
  return {pixels, width, height, alpha: wide === 4};
}
