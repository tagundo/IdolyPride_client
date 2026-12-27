// SPDX-License-Identifier: AGPL-3.0-or-later
// Reads and writes the texture blocks of the game (ASTC, LDR), written from the public Khronos specification.
//
// A block that an edit does not touch keeps its original 16 bytes, so only the edited parts are encoded again.

// Every number range of the format: [levels, bits, trits, quints].
const RANGES = [[2,1,0,0],[3,0,1,0],[4,2,0,0],[5,0,0,1],[6,1,1,0],[8,3,0,0],[10,1,0,1],[12,2,1,0],[16,4,0,0],[20,2,0,1],
  [24,3,1,0],[32,5,0,0],[40,3,0,1],[48,4,1,0],[64,6,0,0],[80,4,0,1],[96,5,1,0],[128,7,0,0],[160,5,0,1],[192,6,1,0],[256,8,0,0]];
const sequenceBits = (count, range) => count * RANGES[range][1] + (RANGES[range][2] ? Math.ceil(8 * count / 5) : 0) + (RANGES[range][3] ? Math.ceil(7 * count / 3) : 0);

function tritsOf(value) {
  const bit = (from, count) => value >> from & (1 << count) - 1; let rest, t0, t1, t2, t3, t4;
  if (bit(2, 3) === 7) { rest = bit(5, 3) << 2 | bit(0, 2); t4 = t3 = 2; }
  else { rest = bit(0, 5); if (bit(5, 2) === 3) { t4 = 2; t3 = bit(7, 1); } else { t4 = bit(7, 1); t3 = bit(5, 2); } }
  if ((rest & 3) === 3) { t2 = 2; t1 = rest >> 4 & 1; t0 = rest >> 3 & 1 ? 2 : rest >> 2 & 1; }
  else if ((rest >> 2 & 3) === 3) { t2 = t1 = 2; t0 = rest & 3; }
  else { t2 = rest >> 4 & 1; t1 = rest >> 2 & 3; t0 = rest >> 1 & 1 ? 2 : rest & 1; }
  return [t0, t1, t2, t3, t4];
}
function quintsOf(value) {
  const bit = (from, count) => value >> from & (1 << count) - 1; let rest, q0, q1, q2;
  if (bit(1, 2) === 3 && bit(5, 2) === 0) { const low = bit(0, 1); return [4, 4, low << 2 | (bit(4, 1) & ~low) << 1 | bit(3, 1) & ~low]; }
  if (bit(1, 2) === 3) { q2 = 4; rest = bit(3, 2) << 3 | (~bit(5, 2) & 3) << 1 | bit(0, 1); } else { q2 = bit(5, 2); rest = bit(0, 5); }
  if ((rest & 7) === 5) { q1 = 4; q0 = rest >> 3 & 3; } else { q1 = rest >> 3 & 3; q0 = rest & 7; }
  return [q0, q1, q2];
}
const TRITS = Array.from({length: 256}, (_, value) => tritsOf(value)), QUINTS = Array.from({length: 128}, (_, value) => quintsOf(value));
const FROM_TRITS = new Uint8Array(243), FROM_QUINTS = new Uint8Array(125);
for (let value = 255; value >= 0; value--) { const t = TRITS[value]; FROM_TRITS[t[0] + 3 * (t[1] + 3 * (t[2] + 3 * (t[3] + 3 * t[4])))] = value; }
for (let value = 127; value >= 0; value--) { const q = QUINTS[value]; if (q[0] < 5) FROM_QUINTS[q[0] + 5 * (q[1] + 5 * q[2])] = value; }

const repeat = (value, bits, to) => { let out = 0, left = to; while (left > 0) { left -= bits; out |= left >= 0 ? value << left : value >> -left; } return out; };
/** The colour 0-255 that every stored number of a range means. */
const COLORS = RANGES.map(([levels, bits, trits, quints]) => Array.from({length: levels}, (_, value) => {
  if (!trits && !quints) return repeat(value, bits, 8);
  if (!bits) return trits ? [0, 128, 255][value] : [0, 64, 128, 191, 255][value];
  const all = value & 1 ? 0x1ff : 0, digit = value >> bits, x = value >> 1 & (1 << bits - 1) - 1;
  const scale = trits ? [0, 204, 93, 44, 22, 11, 5][bits] : [0, 113, 54, 26, 13, 6][bits];
  const add = trits ? [0, 0, x * 0x116, x << 7 | x << 2 | x, x << 6 | x, x << 5 | x >> 2, x << 4 | x >> 4][bits]
    : [0, 0, x * 0x10c, x << 7 | x << 1 | x >> 1, x << 6 | x >> 1, x << 5 | x >> 3][bits];
  return all & 0x80 | ((digit * scale + add) ^ all) >> 2;
}));
/** The weight 0-64 that every stored number of a range means. */
const WEIGHTS = RANGES.slice(0, 12).map(([levels, bits, trits, quints]) => Array.from({length: levels}, (_, value) => {
  let out;
  if (!trits && !quints) out = repeat(value, bits, 6);
  else if (!bits) out = trits ? [0, 32, 63][value] : [0, 16, 32, 47, 63][value];
  else {
    const all = value & 1 ? 0x7f : 0, digit = value >> bits, x = value >> 1 & (1 << bits - 1) - 1;
    const scale = trits ? [0, 50, 23, 11][bits] : [0, 28, 13][bits], add = trits ? [0, 0, x * 0x45, x << 5 | x][bits] : [0, 0, x * 0x42][bits];
    out = all & 0x20 | ((digit * scale + add) ^ all) >> 2;
  }
  return out > 32 ? out + 1 : out;
}));

function modeOf(mode) {
  let width, height, range, high = mode >> 9 & 1, dual = mode >> 10 & 1; const a = mode >> 5 & 3, b = mode >> 7 & 3;
  if (mode & 3) {
    range = mode >> 4 & 1 | (mode & 3) << 1;
    [width, height] = [[b + 4, a + 2], [b + 8, a + 2], [a + 2, b + 8], b & 2 ? [(b & 1) + 2, a + 2] : [a + 2, (b & 1) + 6]][mode >> 2 & 3];
  } else {
    range = mode >> 4 & 1 | (mode >> 2 & 3) << 1;
    if (b === 0) [width, height] = [12, a + 2]; else if (b === 1) [width, height] = [a + 2, 12];
    else if (b === 2) { [width, height] = [a + 6, (mode >> 9 & 3) + 6]; high = dual = 0; }
    else if (a < 2) [width, height] = a ? [10, 6] : [6, 10]; else return null;
  }
  if (range < 2) return null;
  range += high * 6 - 2; const count = width * height * (dual + 1), bits = sequenceBits(count, range);
  return count > 64 || bits < 24 || bits > 96 ? null : {width, height, range, dual, count, bits};
}
const MODES = Array.from({length: 2048}, (_, mode) => modeOf(mode));

function infill(blockWidth, blockHeight, width, height) {
  const at = new Uint8Array(blockWidth * blockHeight * 4), part = new Uint8Array(blockWidth * blockHeight * 4);
  const dx = Math.floor((1024 + (blockWidth >> 1)) / (blockWidth - 1)), dy = Math.floor((1024 + (blockHeight >> 1)) / (blockHeight - 1));
  for (let y = 0, i = 0; y < blockHeight; y++) for (let x = 0; x < blockWidth; x++, i += 4) {
    const gx = dx * x * (width - 1) + 32 >> 6, gy = dy * y * (height - 1) + 32 >> 6, fx = gx & 15, fy = gy & 15, start = (gy >> 4) * width + (gx >> 4), both = fx * fy + 8 >> 4;
    const parts = [16 - fx - fy + both, fx - both, fy - both, both], places = [start, start + 1, start + width, start + width + 1];
    for (let k = 0; k < 4; k++) { part[i + k] = parts[k]; at[i + k] = parts[k] ? places[k] : 0; }
  }
  return {at, part};
}

const mix = value => { value ^= value >>> 15; value = value - (value << 17) >>> 0; value = value + (value << 7) >>> 0; value = value + (value << 4) >>> 0;
  value ^= value >>> 5; value = value + (value << 16) >>> 0; value ^= value >>> 7; value ^= value >>> 3; value = (value ^ value << 6) >>> 0; value ^= value >>> 17; return value >>> 0; };
function partition(seed, x, y, count, small) {
  if (small) { x <<= 1; y <<= 1; }
  const number = mix(seed + (count - 1) * 1024), s = Array.from({length: 8}, (_, i) => { const v = number >>> i * 4 & 15; return v * v; });
  const [a, b] = seed & 1 ? [seed & 2 ? 4 : 5, count === 3 ? 6 : 5] : [count === 3 ? 6 : 5, seed & 2 ? 4 : 5];
  const value = (i, sx, sy, turn) => ((s[i] >> sx) * x + (s[i + 1] >> sy) * y + (number >>> turn)) & 63;
  const v = [value(0, a, b, 14), value(2, a, b, 10), count > 2 ? value(4, a, b, 6) : 0, count > 3 ? value(6, a, b, 2) : 0];
  return v[0] >= v[1] && v[0] >= v[2] && v[0] >= v[3] ? 0 : v[1] >= v[2] && v[1] >= v[3] ? 1 : v[2] >= v[3] ? 2 : 3;
}

const bits = new Uint8Array(16), reversed = new Uint8Array(16);
const REVERSE = Uint8Array.from({length: 256}, (_, value) => { let out = 0; for (let i = 0; i < 8; i++) out |= (value >> i & 1) << 7 - i; return out; });
const take = (from, at, count) => { let value = 0; for (let i = 0; i < count; i++, at++) if (at < 128) value |= (from[at >> 3] >> (at & 7) & 1) << i; return value; };
const put = (to, at, count, value) => { for (let i = 0; i < count; i++, at++) if (value >> i & 1 && at < 128) to[at >> 3] |= 1 << (at & 7); };

function readSequence(from, at, count, range, out) {
  const [, low, trits, quints] = RANGES[range], end = at + sequenceBits(count, range);
  const next = size => { const have = Math.max(0, Math.min(size, end - at)), value = take(from, at, have); at += have; return value; };
  if (!trits && !quints) { for (let i = 0; i < count; i++) out[i] = next(low); return; }
  const group = trits ? 5 : 3, sizes = trits ? [2, 2, 1, 2, 1] : [3, 2, 2];
  for (let i = 0; i < count; i += group) {
    let packed = 0, shift = 0; for (let k = 0; k < group; k++) { const value = next(low); if (i + k < count) out[i + k] = value; packed |= next(sizes[k]) << shift; shift += sizes[k]; }
    const digits = trits ? TRITS[packed] : QUINTS[packed]; for (let k = 0; k < group && i + k < count; k++) out[i + k] |= digits[k] << low;
  }
}
function writeSequence(to, at, values, range) {
  const count = values.length, [, low, trits, quints] = RANGES[range], end = at + sequenceBits(count, range);
  const next = (size, value) => { const have = Math.max(0, Math.min(size, end - at)); put(to, at, have, value); at += have; };
  if (!trits && !quints) { for (const value of values) next(low, value); return; }
  const group = trits ? 5 : 3, sizes = trits ? [2, 2, 1, 2, 1] : [3, 2, 2], base = trits ? 3 : 5;
  for (let i = 0; i < count; i += group) {
    let packed = 0; for (let k = group - 1; k >= 0; k--) packed = packed * base + (i + k < count ? values[i + k] >> low : 0);
    packed = (trits ? FROM_TRITS : FROM_QUINTS)[packed];
    for (let k = 0; k < group; k++) { next(low, i + k < count ? values[i + k] & (1 << low) - 1 : 0); next(sizes[k], packed); packed >>= sizes[k]; }
  }
}

const clamp = value => value < 0 ? 0 : value > 255 ? 255 : value;
function endpoints(mode, v, i, out) {
  const base = k => { const a = v[i + k], b = v[i + k + 1]; const start = b & 0x80 | a >> 1, step = b >> 1 & 63; return [start, step & 32 ? step - 64 : step]; };
  const set = (r0, g0, b0, a0, r1, g1, b1, a1, swap) => {
    if (swap) [r0, g0, b0, a0, r1, g1, b1, a1] = [r1 + b1 >> 1, g1 + b1 >> 1, b1, a1, r0 + b0 >> 1, g0 + b0 >> 1, b0, a0];
    out[0] = clamp(r0); out[1] = clamp(g0); out[2] = clamp(b0); out[3] = clamp(a0); out[4] = clamp(r1); out[5] = clamp(g1); out[6] = clamp(b1); out[7] = clamp(a1); };
  const [a, b, c, d, e, f, g, h] = v.subarray(i, i + 8);
  if (mode === 0) set(a, a, a, 255, b, b, b, 255);
  else if (mode === 1) { const low = a >> 2 | b & 0xc0, high = Math.min(255, low + (b & 63)); set(low, low, low, 255, high, high, high, 255); }
  else if (mode === 4) set(a, a, a, c, b, b, b, d);
  else if (mode === 5) { const [l, dl] = base(0), [m, dm] = base(2); set(l, l, l, m, l + dl, l + dl, l + dl, m + dm); }
  else if (mode === 6) set(a * d >> 8, b * d >> 8, c * d >> 8, 255, a, b, c, 255);
  else if (mode === 10) set(a * d >> 8, b * d >> 8, c * d >> 8, e, a, b, c, f);
  else if (mode === 8) set(a, c, e, 255, b, d, f, 255, b + d + f < a + c + e);
  else if (mode === 12) set(a, c, e, g, b, d, f, h, b + d + f < a + c + e);
  else if (mode === 9 || mode === 13) {
    const [r, dr] = base(0), [s, ds] = base(2), [t, dt] = base(4), [q, dq] = mode === 13 ? base(6) : [255, 0];
    set(r, s, t, q, r + dr, s + ds, t + dt, q + dq, dr + ds + dt < 0);
  } else return false; // An HDR mode; the game's textures hold none.
  return true;
}

const stored = new Uint8Array(64), weights = new Uint8Array(64), values = new Uint8Array(40), ends = [new Int32Array(8), new Int32Array(8), new Int32Array(8), new Int32Array(8)];
const fills = new Map();
const fillOf = (bw, bh, mode) => { const key = bw << 12 | bh << 8 | mode.width << 4 | mode.height; let row = fills.get(key); if (!row) fills.set(key, row = infill(bw, bh, mode.width, mode.height)); return row; };

/** One block of 16 bytes to ``out`` (RGBA, ``bw`` x ``bh``). */
export function decodeBlock(block, bw, bh, out) {
  const texels = bw * bh, first = block[0] | block[1] << 8;
  const plain = (r, g, b, a) => { for (let i = 0; i < texels * 4; i += 4) { out[i] = r; out[i + 1] = g; out[i + 2] = b; out[i + 3] = a; } };
  if ((first & 0x1ff) === 0x1fc) return first & 0x200 ? plain(255, 0, 255, 255) : plain(block[9], block[11], block[13], block[15]);
  const mode = MODES[first & 0x7ff]; if (!mode || mode.width > bw || mode.height > bh) return plain(255, 0, 255, 255);
  const parts = (first >> 11 & 3) + 1; if (mode.dual && parts === 4) return plain(255, 0, 255, 255);
  let below = 128 - mode.bits, at, kinds, seed = 0;
  if (parts === 1) { kinds = [take(block, 13, 4)]; at = 17; }
  else {
    seed = take(block, 13, 10); let kind = take(block, 23, 6); at = 29;
    if ((kind & 3) === 0) kinds = Array(parts).fill(kind >> 2);
    else { const extra = 3 * parts - 4; below -= extra; kind |= take(block, below, extra) << 6; kinds = Array.from({length: parts}, (_, i) => (kind & 3) - 1 + (kind >> 2 + i & 1) << 2 | kind >> 2 + parts + 2 * i & 3); }
  }
  let channel = -1; if (mode.dual) { below -= 2; channel = take(block, below, 2); }
  const count = kinds.reduce((sum, kind) => sum + ((kind >> 2) + 1) * 2, 0); let range = 20; while (range >= 4 && sequenceBits(count, range) > below - at) range--;
  if (range < 4 || count > 18) return plain(255, 0, 255, 255);
  readSequence(block, at, count, range, values); const colors = COLORS[range]; for (let i = 0; i < count; i++) values[i] = colors[values[i]];
  for (let i = 0, from = 0; i < parts; i++) { if (!endpoints(kinds[i], values, from, ends[i])) return plain(255, 0, 255, 255); from += ((kinds[i] >> 2) + 1) * 2; }
  for (let i = 0; i < 16; i++) reversed[i] = REVERSE[block[15 - i]];
  readSequence(reversed, 0, mode.count, mode.range, stored); const meaning = WEIGHTS[mode.range]; for (let i = 0; i < mode.count; i++) weights[i] = meaning[stored[i]];
  const {at: places, part} = fillOf(bw, bh, mode), step = mode.dual + 1, small = texels < 31;
  for (let i = 0; i < texels; i++) {
    const k = i * 4, end = ends[parts === 1 ? 0 : partition(seed, i % bw, i / bw | 0, parts, small)];
    const weigh = plane => weights[places[k] * step + plane] * part[k] + weights[places[k + 1] * step + plane] * part[k + 1] + weights[places[k + 2] * step + plane] * part[k + 2] + weights[places[k + 3] * step + plane] * part[k + 3] + 8 >> 4;
    const w = weigh(0), second = channel < 0 ? w : weigh(1);
    for (let c = 0; c < 4; c++) { const t = c === channel ? second : w; out[k + c] = (end[c] * 257 * (64 - t) + end[c + 4] * 257 * t + 32 >> 6) >> 8; }
  }
}

/** A whole image. The rows keep the order of the file, which for Unity starts at the bottom. */
export function decodeImage(raw, width, height, bw, bh) {
  const out = new Uint8ClampedArray(width * height * 4), texels = new Uint8Array(bw * bh * 4); let from = 0;
  for (let y = 0; y < height; y += bh) for (let x = 0; x < width; x += bw, from += 16) {
    decodeBlock(raw.subarray(from, from + 16), bw, bh, texels); const right = Math.min(bw, width - x) * 4;
    for (let row = 0; row < bh && y + row < height; row++) out.set(texels.subarray(row * bw * 4, row * bw * 4 + right), ((y + row) * width + x) * 4);
  }
  return out;
}

// The encoder tries a few layouts for each block, all with one pair of colours, or two pairs for a block with an edge.
const nearest = table => { const out = new Uint8Array(table.length > 255 ? 256 : Math.max(...table) + 1); for (let v = 0; v < out.length; v++) { let best = 0; table.forEach((x, i) => { if (Math.abs(x - v) < Math.abs(table[best] - v)) best = i; }); out[v] = best; } return out; };
const COLOR_AT = COLORS.map((table, i) => i < 4 ? null : nearest(table)), WEIGHT_AT = WEIGHTS.map(nearest);
const modeFor = (width, height, range) => MODES.findIndex(mode => mode && mode.width === width && mode.height === height && mode.range === range && !mode.dual);
const layouts = new Map();
function layoutsOf(bw, bh) {
  const key = bw << 4 | bh; let rows = layouts.get(key);
  if (!rows) {
    const make = (width, height, range, parts) => { if (width > bw || height > bh) return null; const mode = modeFor(width, height, range); if (mode < 0) return null;
      const at = parts === 1 ? 17 : 29, left = 128 - MODES[mode].bits - at, pick = count => { let r = 20; while (r >= 4 && sequenceBits(count, r) > left) r--; return r; };
      return {mode, range, parts, at, count: width * height, fill: infill(bw, bh, width, height), rgb: pick(6 * parts), rgba: pick(8 * parts)}; };
    const pairs = bw > 5 ? [[6, 6, 2], [6, 6, 1], [5, 5, 5], [6, 5, 3], [4, 4, 8], [6, 4, 5], [4, 6, 5]] : [[bw, bh, 5], [bw, bh, 7], [bw, bh, 8], [bw, bh, 4], [bw, bh, 2]];
    const two = bw > 5 ? [[6, 6, 0], [5, 5, 1], [4, 4, 2]] : [[bw, bh, 2], [bw, bh, 1]];
    rows = {one: pairs.map(row => make(...row, 1)).filter(Boolean), two: two.map(row => make(...row, 2)).filter(row => row && row.rgb >= 4), masks: []};
    const seen = new Set(); for (let seed = 0; seed < 1024 && rows.masks.length < 160; seed++) {
      const mask = Uint8Array.from({length: bw * bh}, (_, i) => partition(seed, i % bw, i / bw | 0, 2, bw * bh < 31)), ones = mask.reduce((a, b) => a + b, 0);
      if (ones < 4 || ones > bw * bh - 4) continue; const text = (mask[0] ? mask.map(v => 1 - v) : mask).join(""); if (!seen.has(text)) { seen.add(text); rows.masks.push({seed, mask}); } }
    layouts.set(key, rows);
  }
  return rows;
}

const mean = new Float64Array(4), axis = new Float64Array(4), ideal = new Float64Array(144), low = [new Float64Array(4), new Float64Array(4)], high = [new Float64Array(4), new Float64Array(4)];
const grid = new Float64Array(64), share = new Float64Array(64), chosen = new Uint8Array(64), filled = new Uint8Array(144), codes = new Uint8Array(16), decodedEnds = new Int32Array(16), bestBlock = new Uint8Array(16);

/** The line through the colours of one part: its ends, and where every texel lies on it (0-1). */
function line(px, texels, mask, part, channels) {
  let count = 0; mean.fill(0); for (let i = 0; i < texels; i++) if (!mask || mask[i] === part) { count++; for (let c = 0; c < channels; c++) mean[c] += px[i * 4 + c]; }
  for (let c = 0; c < channels; c++) mean[c] /= count || 1;
  let far = -1; for (let i = 0; i < texels; i++) if (!mask || mask[i] === part) { let d = 0; for (let c = 0; c < channels; c++) d += (px[i * 4 + c] - mean[c]) ** 2; if (d > far) { far = d; for (let c = 0; c < channels; c++) axis[c] = px[i * 4 + c] - mean[c]; } }
  if (far > 0) for (let turn = 0; turn < 4; turn++) {
    let x = 0, y = 0, z = 0, w = 0; for (let i = 0; i < texels; i++) if (!mask || mask[i] === part) { let d = 0; for (let c = 0; c < channels; c++) d += (px[i * 4 + c] - mean[c]) * axis[c];
      x += d * (px[i * 4] - mean[0]); y += d * (px[i * 4 + 1] - mean[1]); z += d * (px[i * 4 + 2] - mean[2]); if (channels > 3) w += d * (px[i * 4 + 3] - mean[3]); }
    const size = Math.hypot(x, y, z, w) || 1; axis[0] = x / size; axis[1] = y / size; axis[2] = z / size; axis[3] = w / size; }
  let min = 0, max = 0, first = true; for (let i = 0; i < texels; i++) if (!mask || mask[i] === part) { let d = 0; if (far > 0) for (let c = 0; c < channels; c++) d += (px[i * 4 + c] - mean[c]) * axis[c]; ideal[i] = d; if (first || d < min) min = d; if (first || d > max) max = d; first = false; }
  for (let c = 0; c < 4; c++) { low[part][c] = c < channels ? mean[c] + axis[c] * min : 255; high[part][c] = c < channels ? mean[c] + axis[c] * max : 255; }
  const span = max - min || 1; for (let i = 0; i < texels; i++) if (!mask || mask[i] === part) ideal[i] = (ideal[i] - min) / span;
}

/** Rounds one layout; returns its squared error and leaves the numbers in ``chosen`` and ``codes``. */
function attempt(px, texels, layout, mask, channels, limit) {
  const {fill, count, range, parts} = layout, colorRange = channels > 3 ? layout.rgba : layout.rgb; if (colorRange < 4) return Infinity;
  const table = COLORS[colorRange], at = COLOR_AT[colorRange], weightTable = WEIGHTS[range], weightAt = WEIGHT_AT[range];
  const fitWeights = () => {
    grid.fill(0, 0, count); share.fill(0, 0, count);
    for (let i = 0; i < texels; i++) for (let k = i * 4; k < i * 4 + 4; k++) { const p = fill.part[k]; if (p) { grid[fill.at[k]] += p * p * ideal[i]; share[fill.at[k]] += p * p; } }
    for (let g = 0; g < count; g++) chosen[g] = weightAt[Math.round(clamp(255 * (share[g] ? grid[g] / share[g] : 0)) * 64 / 255)];
    for (let i = 0; i < texels; i++) { let sum = 8; for (let k = i * 4; k < i * 4 + 4; k++) sum += weightTable[chosen[fill.at[k]]] * fill.part[k]; filled[i] = sum >> 4; } };
  const fitColors = () => { // Least squares for the ends, for the weights as they were rounded.
    for (let part = 0; part < parts; part++) { let aa = 0, ab = 0, bb = 0; const xa = [0, 0, 0, 0], xb = [0, 0, 0, 0];
      for (let i = 0; i < texels; i++) if (!mask || mask[i] === part) { const b = filled[i] / 64, a = 1 - b; aa += a * a; ab += a * b; bb += b * b; for (let c = 0; c < channels; c++) { xa[c] += a * px[i * 4 + c]; xb[c] += b * px[i * 4 + c]; } }
      const det = aa * bb - ab * ab; if (det > 1e-3) for (let c = 0; c < channels; c++) { low[part][c] = clamp((xa[c] * bb - xb[c] * ab) / det); high[part][c] = clamp((xb[c] * aa - xa[c] * ab) / det); } } };
  fitWeights(); fitColors();
  for (let part = 0; part < parts; part++) { const o = part * 2 * channels, e = part * 8; let a = 0, b = 0;
    for (let c = 0; c < 4; c++) { if (c < channels) { codes[o + c * 2] = at[Math.round(clamp(low[part][c]))]; codes[o + c * 2 + 1] = at[Math.round(clamp(high[part][c]))]; decodedEnds[e + c] = table[codes[o + c * 2]]; decodedEnds[e + c + 4] = table[codes[o + c * 2 + 1]]; }
      else decodedEnds[e + c] = decodedEnds[e + c + 4] = 255; if (c < 3) { a += decodedEnds[e + c]; b += decodedEnds[e + c + 4]; } }
    if (b < a) { if (parts > 1) return Infinity; // The format reads such a pair the other way round, so the weights turn with it.
      for (let c = 0; c < channels; c++) { [codes[c * 2], codes[c * 2 + 1]] = [codes[c * 2 + 1], codes[c * 2]]; }
      for (let c = 0; c < 4; c++) [decodedEnds[c], decodedEnds[c + 4]] = [decodedEnds[c + 4], decodedEnds[c]];
      for (let g = 0; g < count; g++) chosen[g] = weightAt[64 - weightTable[chosen[g]]];
      for (let i = 0; i < texels; i++) { let sum = 8; for (let k = i * 4; k < i * 4 + 4; k++) sum += weightTable[chosen[fill.at[k]]] * fill.part[k]; filled[i] = sum >> 4; } } }
  let error = 0; for (let i = 0; i < texels && error < limit; i++) { const e = mask ? mask[i] * 8 : 0, w = filled[i]; for (let c = 0; c < channels; c++) { const d = ((decodedEnds[e + c] * (64 - w) + decodedEnds[e + c + 4] * w + 32) >> 6) - px[i * 4 + c]; error += d * d; } }
  return error;
}

function pack(layout, seed, channels, out) {
  out.fill(0); put(out, 0, 11, layout.mode); put(out, 11, 2, layout.parts - 1); const kind = channels > 3 ? 12 : 8;
  if (layout.parts === 1) put(out, 13, 4, kind); else { put(out, 13, 10, seed); put(out, 23, 6, kind << 2); }
  writeSequence(out, layout.at, codes.subarray(0, layout.parts * channels * 2), channels > 3 ? layout.rgba : layout.rgb);
  bits.fill(0); writeSequence(bits, 0, chosen.subarray(0, layout.count), layout.range); for (let i = 0; i < 16; i++) out[15 - i] |= REVERSE[bits[i]];
}

/** RGBA texels of one block to 16 bytes. */
export function encodeBlock(px, bw, bh, out) {
  const texels = bw * bh, {one, two, masks} = layoutsOf(bw, bh); let flat = true, channels = 3;
  for (let i = 0; i < texels * 4; i++) { if (px[i] !== px[i & 3]) flat = false; if ((i & 3) === 3 && px[i] !== 255) channels = 4; }
  if (flat) { out[0] = 0xfc; out[1] = 0xfd; out.fill(255, 2, 8); for (let c = 0; c < 4; c++) out[8 + c * 2] = out[9 + c * 2] = px[c]; return; }
  let best = Infinity; line(px, texels, null, 0, channels); const first = [low[0].slice(), high[0].slice()];
  for (const layout of one) { low[0].set(first[0]); high[0].set(first[1]); const error = attempt(px, texels, layout, null, channels, best); if (error < best) { best = error; pack(layout, 0, channels, bestBlock); } }
  if (best > texels * channels * 6 && two.length) { // An edge between two colours: the masks that split it best, by their own means.
    const ranked = masks.map(row => { const sums = [0, 0, 0, 0, 0, 0, 0, 0], count = [0, 0]; for (let i = 0; i < texels; i++) { const p = row.mask[i]; count[p]++; for (let c = 0; c < channels; c++) sums[p * 4 + c] += px[i * 4 + c]; }
      let gain = 0; for (let p = 0; p < 2; p++) for (let c = 0; c < channels; c++) gain += sums[p * 4 + c] ** 2 / count[p]; return [gain, row]; }).sort((a, b) => b[0] - a[0]);
    for (const [, row] of ranked.slice(0, 6)) { line(px, texels, row.mask, 0, channels); line(px, texels, row.mask, 1, channels);
      const ends = [low[0].slice(), high[0].slice(), low[1].slice(), high[1].slice()], places = ideal.slice(0, texels);
      for (const layout of two) { for (let p = 0; p < 2; p++) { low[p].set(ends[p * 2]); high[p].set(ends[p * 2 + 1]); } ideal.set(places);
        const error = attempt(px, texels, layout, row.mask, channels, best); if (error < best) { best = error; pack(layout, row.seed, channels, bestBlock); } } }
  }
  out.set(bestBlock);
}

/** Changes the blocks of ``raw`` whose texels differ between ``before`` and ``after``. Returns how many. */
export function encodeChanges(raw, before, after, width, height, bw, bh) {
  const px = new Uint8Array(bw * bh * 4); let from = 0, count = 0; const old = new Uint32Array(before.buffer, before.byteOffset, width * height), now = new Uint32Array(after.buffer, after.byteOffset, width * height), words = new Uint32Array(px.buffer);
  for (let y = 0; y < height; y += bh) for (let x = 0; x < width; x += bw, from += 16) {
    let same = true; for (let row = 0; row < bh; row++) { const line = Math.min(y + row, height - 1) * width; for (let column = 0; column < bw; column++) { const at = line + Math.min(x + column, width - 1); words[row * bw + column] = now[at]; if (now[at] !== old[at]) same = false; } }
    if (!same) { encodeBlock(px, bw, bh, raw.subarray(from, from + 16)); count++; }
  }
  return count;
}
