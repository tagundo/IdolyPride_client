// SPDX-License-Identifier: AGPL-3.0-or-later
// Pictures with more room. The sizes that the game's makers drew stay in the file as the smaller sizes of the new picture,
// bit for bit; only the sizes above them are made, by drawing the old picture larger.
import {decodeImage, encodeBlock} from "./astc.js";

export const LARGEST = 4096;
/** Between four neighbours (Catmull and Rom): smooth, without washing the lines out. */
const shares = t => [((-t + 2) * t - 1) * t / 2, ((3 * t - 5) * t * t + 2) / 2, ((-3 * t + 4) * t + 1) * t / 2, (t - 1) * t * t / 2];

/** A picture ``by`` times as large, rows ``from`` to ``to`` of it. ``first`` is the row of the old picture that ``pixels`` begin with. */
export function larger(pixels, width, height, by, from = 0, to = height * by, first = 0) {
  const wide = width * by, rows = pixels.length / 4 / width, out = new Uint8ClampedArray(wide * (to - from) * 4), at = Array.from({length: by}, (_, i) => shares(((i + .5) / by + .5) % 1)), step = i => Math.floor((i + .5) / by - .5), line = new Float32Array(width * 4);
  for (let y = from; y < to; y++) { const top = step(y), s = at[y % by]; line.fill(0); for (let k = 0; k < 4; k++) { const row = Math.max(0, Math.min(rows - 1, Math.max(0, Math.min(height - 1, top - 1 + k)) - first)) * width * 4; for (let i = 0; i < line.length; i++) line[i] += pixels[row + i] * s[k]; }
    for (let x = 0; x < wide; x++) { const left = step(x), q = at[x % by], to4 = ((y - from) * wide + x) * 4; for (let c = 0; c < 4; c++) { let sum = 0; for (let k = 0; k < 4; k++) sum += line[Math.max(0, Math.min(width - 1, left - 1 + k)) * 4 + c] * q[k]; out[to4 + c] = sum; } } }
  return out;
}

/** The blocks of an enlarged picture, rows of blocks ``from`` to ``to``: a part of the work for one worker. ``raw`` holds the largest old size. */
export function band({raw, width, height, block, by, from, to}) {
  const wide = width * by, high = height * by, y0 = from * block, y1 = Math.min(high, to * block), cells = Math.ceil(width / block), rows = Math.ceil(height / block), low = Math.max(0, Math.floor(Math.floor(y0 / by - 2) / block)), top = Math.min(rows, Math.ceil((y1 / by + 3) / block)), first = low * block, last = Math.min(height, top * block);
  const old = decodeImage(raw.subarray(low * cells * 16, top * cells * 16), width, last - first, block, block), now = larger(old, width, height, by, y0, y1, first), across = Math.ceil(wide / block), out = new Uint8Array(across * (to - from) * 16), px = new Uint8Array(block * block * 4), words = new Uint32Array(px.buffer), all = new Uint32Array(now.buffer);
  for (let j = 0; j < to - from; j++) for (let i = 0; i < across; i++) { for (let y = 0; y < block; y++) { const line = Math.min(y1 - y0 - 1, j * block + y) * wide; for (let x = 0; x < block; x++) words[y * block + x] = all[line + Math.min(wide - 1, i * block + x)]; } const at = (j * across + i) * 16; encodeBlock(px, block, block, out.subarray(at, at + 16)); }
  return out;
}
/** The jobs that make a picture ``by`` times as large: for each new size some bands, the largest size first. */
export function bandsOf({levels: [{raw}], width, height, block}, by, rows = 48) { const jobs = []; for (let size = by; size > 1; size /= 2) { const all = Math.ceil(height * size / block); for (let from = 0; from < all; from += rows) jobs.push({raw, width, height, block, by: size, from, to: Math.min(all, from + rows)}); } return jobs; }
const joined = list => { const out = new Uint8Array(list.reduce((sum, raw) => sum + raw.length, 0)); let at = 0; for (const raw of list) { out.set(raw, at); at += raw.length; } return out; };

/** Gives a texture of an open model its new sizes. ``bands``: what the jobs made, in their order. */
export function widened(texture, by, bands) {
  const raw = joined([...bands, texture.raw]), width = texture.width * by, height = texture.height * by, levels = []; let at = 0; const old = texture.levels.length;
  for (let level = 0; level < old + Math.log2(by); level++) { const w = Math.max(1, width >> level), h = Math.max(1, height >> level), size = Math.ceil(w / texture.block) * Math.ceil(h / texture.block) * 16; levels.push({width: w, height: h, raw: raw.subarray(at, at += size)}); } return Object.assign(texture, {width, height, raw, levels});
}
/** Puts the new sizes into the file, where the old ones were kept. ``grown``: {name of a texture: {by, raw: the new sizes, one after the other}}. Open the model again afterwards. */
export function grow(bundle, grown) {
  const assets = bundle.assets[0]; for (const object of assets.objects.filter(row => row.type === "Texture2D")) { const value = assets.read(object), want = grown[value.m_Name]; if (!want) continue; const {m_StreamData: stream} = value, old = stream.size ? bundle.stream(stream) : value["image data"], raw = joined([want.raw, old]); let to = stream;
    if (stream.size) { const store = bundle.nodes.find(node => node.path === stream.path.split("/").pop()), at = store.bytes.length + (-store.bytes.length & 15), bytes = new Uint8Array(at + raw.length); old.fill(0); bytes.set(store.bytes); bytes.set(raw, at); store.bytes = bytes; store.size = bytes.length; to = {...stream, offset: typeof stream.offset === "bigint" ? BigInt(at) : at, size: raw.length}; } // The old place packs to nothing.
    assets.replace(object, assets.pack(object, {...value, m_Width: value.m_Width * want.by, m_Height: value.m_Height * want.by, m_MipCount: value.m_MipCount + Math.log2(want.by), m_CompleteImageSize: raw.length, "image data": stream.size ? new Uint8Array(0) : raw, m_StreamData: to})); }
}
