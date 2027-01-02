// SPDX-License-Identifier: AGPL-3.0-or-later
// Painting on the model. A stroke is a path on the screen; every texel that can be seen under it takes the colour, so the
// seams of a picture and its folds do not matter. What a stroke changed is kept in small squares, to take it back.
import {under} from "./cut.js";

const TILE = 64, NEAR = .004, EDGE = 1.5, BRIGHT = 1.6; // Texels of a square; metres between a place and what is drawn in front of it; texels beyond a triangle, for the seams; the most that a light place of the cloth makes a colour lighter.
const light = (r, g, b) => .299 * r + .587 * g + .114 * b;
const wrapped = (i, size) => (i % size + size) % size;

/** The squares of one picture that were touched: what they held before, and how strongly the stroke covers them. */
class Sheet {
  constructor(texture, pixels, plain) { Object.assign(this, {texture, pixels, plain, width: texture.width, height: texture.height, words: new Uint32Array(pixels.buffer, pixels.byteOffset, texture.width * texture.height), across: Math.ceil(texture.width / TILE), tiles: new Map(), box: null}); }
  tile(x, y) { const at = (y / TILE | 0) * this.across + (x / TILE | 0); let tile = this.tiles.get(at); if (!tile) { this.tiles.set(at, tile = {was: new Uint32Array(TILE * TILE), cover: new Uint8Array(TILE * TILE)}); each(this, at, (from, to, size) => tile.was.set(this.words.subarray(to, to + size), from)); } return tile; }
  changed(x, y) { const box = this.box ??= [x, y, x, y]; if (x < box[0]) box[0] = x; if (y < box[1]) box[1] = y; if (x > box[2]) box[2] = x; if (y > box[3]) box[3] = y; }
}
/** The rows of square ``at`` of a picture: place in the square, place in the picture, and how many texels. */
function each({width, height}, at, use) { const across = Math.ceil(width / TILE), x = at % across * TILE, y = (at / across | 0) * TILE, size = Math.min(TILE, width - x); for (let row = 0; row < TILE && y + row < height; row++) use(row * TILE, (y + row) * width + x, size); }

/** Where the corners of a triangle lie: on the screen with their distance, and in the picture in texels. */
function corners(screen, n, row, t, uv, {width, height}) {
  const at = screen.places[n], list = row.index, out = []; for (let k = 0; k < 3; k++) { const p = list[t * 3 + k]; out.push([at[p * 3], at[p * 3 + 1], at[p * 3 + 2], uv[p * 2] * width - .5, uv[p * 2 + 1] * height - .5]); } return out;
}
const area2 = (a, b, c, x, y) => (b[x] - a[x]) * (c[y] - a[y]) - (c[x] - a[x]) * (b[y] - a[y]);

/** Calls ``use(x, y, u, v)`` for the texels of a triangle and a small margin around it. The shares stay inside the triangle. */
function texels([a, b, c], use) {
  const size = area2(a, b, c, 3, 4); if (Math.abs(size) < 1e-6) return; const xs = [a[3], b[3], c[3]], ys = [a[4], b[4], c[4]];
  for (let y = Math.ceil(Math.min(...ys) - EDGE); y <= Math.max(...ys) + EDGE; y++) for (let x = Math.ceil(Math.min(...xs) - EDGE); x <= Math.max(...xs) + EDGE; x++) {
    let u = ((x - a[3]) * (c[4] - a[4]) - (c[3] - a[3]) * (y - a[4])) / size, v = ((b[3] - a[3]) * (y - a[4]) - (x - a[3]) * (b[4] - a[4])) / size;
    if (u < 0 || v < 0 || u + v > 1) { u = Math.max(0, u); v = Math.max(0, v); if (u + v > 1) { const sum = u + v; u /= sum; v /= sum; } const w = 1 - u - v; if (Math.abs(a[3] * w + b[3] * u + c[3] * v - x) > EDGE || Math.abs(a[4] * w + b[4] * u + c[4] * v - y) > EDGE) continue; }
    use(x, y, u, v); }
}

export class Stroke {
  /** ``style``: {mode: "brush" or "erase", color, by: 0 to 1, size: pixels of the screen, soft: 0 to 1, tone: whether light and dark of the cloth stay}.
   *  ``sheetOf(mesh, part)`` gives the pictures to paint there: [{texture, pixels to change, plain: pixels of the original}]. */
  constructor(style, meshes, sheetOf) { Object.assign(this, {style, meshes, sheetOf, sheets: new Map(), known: new Map(), last: null, tone: null}); this.parts = meshes.map(mesh => { const out = []; (mesh.whole ?? mesh.parts).forEach((part, i) => { for (let t = 0; t < part.length; t += 3) out.push(i); }); return Uint16Array.from(out); }); }

  #sheets(mesh, part) { const name = mesh * 65536 + part; let found = this.known.get(name); if (!found) this.known.set(name, found = this.#open(mesh, part)); return found; }
  #open(mesh, part) { return this.sheetOf(mesh, part).map(({texture, pixels, plain}) => { let sheet = this.sheets.get(texture); if (!sheet) this.sheets.set(texture, sheet = new Sheet(texture, pixels(), plain)); return sheet; }); }

  /** A texel takes the colour as far as ``share`` of 255 is more than it had from this stroke. */
  #put(sheet, x, y, share) {
    x = wrapped(x, sheet.width); y = wrapped(y, sheet.height); const tile = sheet.tile(x, y), at = y % TILE * TILE + x % TILE; if (share <= tile.cover[at]) return; tile.cover[at] = share;
    const was = tile.was[at], r = was & 255, g = was >> 8 & 255, b = was >> 16 & 255, to = (y * sheet.width + x) * 4, {pixels, plain} = sheet, part = share / 255 * this.style.by; let ink = this.style.color;
    if (this.style.mode === "erase") ink = [plain[to], plain[to + 1], plain[to + 2]]; else if (this.style.tone && this.tone) { const by = Math.min(BRIGHT, light(r, g, b) / this.tone); ink = ink.map(v => Math.min(255, v * by)); }
    pixels[to] = r + (ink[0] - r) * part; pixels[to + 1] = g + (ink[1] - g) * part; pixels[to + 2] = b + (ink[2] - b) * part; if (this.style.mode === "erase" && part > .5) pixels[to + 3] = plain[to + 3]; sheet.changed(x, y);
  }

  /** From the last place to this one, on pictures of the screen (cut.js ``screenOf``): one as it is seen, and one of the other side of the body. */
  to(x, y, screens, layer) {
    const [x0, y0] = this.last ?? [x, y]; this.last = [x, y]; const {size, soft} = this.style, dx = x - x0, dy = y - y0, long = dx * dx + dy * dy;
    for (const screen of screens) { const {width, height, ids, depth, rows, starts} = screen;
      rows.forEach((row, n) => { if (row.layer !== layer) return; const mesh = this.meshes[row.mesh], at = screen.places[n], {index} = row; if (!mesh.uv) return;
        for (let t = 0; t < index.length / 3; t++) { const a = index[t * 3] * 3, b = index[t * 3 + 1] * 3, c = index[t * 3 + 2] * 3, ax = at[a], ay = at[a + 1], bx = at[b], by = at[b + 1], cx = at[c], cy = at[c + 1], turn = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay); if (!(turn > 1e-6)) continue;
          if (Math.min(ax, bx, cx) > Math.max(x, x0) + size || Math.max(ax, bx, cx) < Math.min(x, x0) - size || Math.min(ay, by, cy) > Math.max(y, y0) + size || Math.max(ay, by, cy) < Math.min(y, y0) - size) continue;
          for (const sheet of this.#sheets(row.mesh, this.parts[row.mesh][t])) { const [p, q, r] = corners(screen, n, row, t, mesh.uv, sheet), flat = Math.abs(area2(p, q, r, 3, 4)); if (flat < 1e-6) continue;
            const texel = Math.sqrt(turn / flat), edge = Math.max(texel, 1), reach = Math.max(size, texel * .75) + edge / 2, ramp = Math.max(size * soft, edge), number = starts[n] + t; // A brush finer than a texel still paints one.
            texels([p, q, r], (i, j, u, v) => { const w = 1 - u - v, far = w * p[2] + u * q[2] + v * r[2], sx = (p[0] * p[2] * w + q[0] * q[2] * u + r[0] * r[2] * v) / far, sy = (p[1] * p[2] * w + q[1] * q[2] * u + r[1] * r[2] * v) / far; // Even on the model, so not quite even on the screen.
              const along = long ? Math.max(0, Math.min(1, ((sx - x0) * dx + (sy - y0) * dy) / long)) : 0, d = Math.hypot(sx - x0 - dx * along, sy - y0 - dy * along); if (d >= reach) return; const px = sx | 0, py = sy | 0; if (px < 0 || py < 0 || px >= width || py >= height) return;
              const place = py * width + px; if (ids[place] !== number && !(far < depth[place] + NEAR)) return; const inside = Math.min(1, (reach - d) / ramp); this.#put(sheet, i, j, Math.round(inside * inside * (3 - 2 * inside) * 255)); }); } } }); }
  }

  /** Whole triangles at once: ``list`` of the mesh with this number. */
  fill(number, list) { const mesh = this.meshes[number], all = mesh.whole ?? mesh.parts, starts = []; let first = 0; for (const part of all) { starts.push(first); first += part.length / 3; }
    const over = use => { for (const t of list) { const part = this.parts[number][t], corner = k => all[part][(t - starts[part]) * 3 + k]; for (const sheet of this.#sheets(number, part)) texels([0, 1, 2].map(k => [0, 0, 1, mesh.uv[corner(k) * 2] * sheet.width - .5, mesh.uv[corner(k) * 2 + 1] * sheet.height - .5]), (x, y) => use(sheet, x, y)); } };
    if (this.style.tone) { let sum = 0, count = 0; over(({pixels, width, height}, x, y) => { const at = (wrapped(y, height) * width + wrapped(x, width)) * 4; sum += light(pixels[at], pixels[at + 1], pixels[at + 2]); count++; }); if (count) this.tone = Math.max(8, sum / count); } // Against the cloth as a whole, not the place that was tapped.
    over((sheet, x, y) => this.#put(sheet, x, y, 255)); }

  /** What changed since the last time, for the picture: [{texture, pixels, box: [left, low, right, high]}]. */
  news() { const out = []; for (const sheet of this.sheets.values()) if (sheet.box) { out.push({texture: sheet.texture, pixels: sheet.pixels, box: sheet.box}); sheet.box = null; } return out; }

  /** The stroke as it is kept: {name of a picture: {width, height, tiles: [[number, before, after]]}}, or null when nothing changed. */
  record() { const out = {}; for (const sheet of this.sheets.values()) { const tiles = []; for (const [at, {was, cover}] of sheet.tiles) { if (!cover.some(Boolean)) continue; const now = new Uint32Array(TILE * TILE); each(sheet, at, (from, to, size) => now.set(sheet.words.subarray(to, to + size), from)); tiles.push([at, was, now]); } if (tiles.length) out[sheet.texture.name] = {width: sheet.width, height: sheet.height, tiles}; } return Object.keys(out).length ? out : null; }
}

/** Puts one side of a kept stroke into a picture: 1 what was before, 2 what came after. Gives the box that changed. */
export function replay({width, height, tiles}, pixels, side) { const words = new Uint32Array(pixels.buffer, pixels.byteOffset, width * height), box = [width, height, 0, 0]; for (const tile of tiles) each({width, height}, tile[0], (from, to, size) => { words.set(tile[side].subarray(from, from + size), to); const x = to % width, y = to / width | 0; box[0] = Math.min(box[0], x); box[1] = Math.min(box[1], y); box[2] = Math.max(box[2], x + size - 1); box[3] = Math.max(box[3], y); }); return box; }
export const weight = record => Object.values(record).reduce((sum, {tiles}) => sum + tiles.length * TILE * TILE * 8, 0);

/** The shade of what a stroke painted on the lit side. ``change`` is reshade of model.js; ``own``: {texture, pixels} of the shade. Gives its part of the record. */
export function shadeOf({width, height, tiles}, {texture, pixels}, change) {
  const sheet = {width: texture.width, height: texture.height}, across = Math.ceil(width / TILE), wide = Math.ceil(sheet.width / TILE), words = new Uint32Array(pixels.buffer, pixels.byteOffset, sheet.width * sheet.height), found = new Map();
  for (const [at, was, now] of tiles) { const left = at % across * TILE, low = (at / across | 0) * TILE, x0 = Math.floor(left * sheet.width / width), y0 = Math.floor(low * sheet.height / height), x1 = Math.min(sheet.width, Math.ceil((left + TILE) * sheet.width / width)), y1 = Math.min(sheet.height, Math.ceil((low + TILE) * sheet.height / height)), w = x1 - x0, h = y1 - y0, pick = [was, now].map(() => new Uint32Array(w * h)), shade = new Uint32Array(w * h);
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const i = y * w + x, from = Math.min(TILE - 1, Math.floor((y0 + y) * height / sheet.height) - low) * TILE + Math.min(TILE - 1, Math.floor((x0 + x) * width / sheet.width) - left); pick[0][i] = was[from]; pick[1][i] = now[from]; shade[i] = words[(y0 + y) * sheet.width + x0 + x]; }
    const bytes = list => new Uint8ClampedArray(list.buffer), next = new Uint32Array(change({next: bytes(pick[1]), base: bytes(pick[0]), shade: bytes(shade), size: {width: w, height: h}, own: {width: w, height: h}}).buffer);
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) { const i = y * w + x; if (next[i] === shade[i]) continue; const px = x0 + x, py = y0 + y, number = (py / TILE | 0) * wide + (px / TILE | 0); let tile = found.get(number); if (!tile) { found.set(number, tile = [number, new Uint32Array(TILE * TILE), new Uint32Array(TILE * TILE)]); each(sheet, number, (from, to, size) => tile[1].set(words.subarray(to, to + size), from)); } words[py * sheet.width + px] = next[i]; } }
  for (const [number, , now] of found.values()) each(sheet, number, (from, to, size) => now.set(words.subarray(to, to + size), from)); return found.size ? {...sheet, tiles: [...found.values()]} : null;
}

/** The colour of the picture at a place of the screen: [r, g, b], or null beside the model. ``read(mesh, part)`` gives {texture, pixels}. */
export function colorAt(screen, x, y, layer, meshes, read) {
  const found = under(screen, x, y, 6); if (!found) return null; const row = screen.rows[found.row], mesh = meshes[row.mesh]; if (row.layer !== layer || !mesh?.uv) return null; let part = 0, t = found.t; for (const list of mesh.whole ?? mesh.parts) { if (t < list.length / 3) break; t -= list.length / 3; part++; }
  const sheet = read(row.mesh, part); if (!sheet) return null; const {texture: {width, height}, pixels} = sheet, [a, b, c] = corners(screen, found.row, row, found.t, mesh.uv, sheet.texture), size = area2(a, b, c, 0, 1); let u = ((x - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (y - a[1])) / size, v = ((b[0] - a[0]) * (y - a[1]) - (x - a[0]) * (b[1] - a[1])) / size; u = Math.max(0, Math.min(1, u)); v = Math.max(0, Math.min(1 - u, v)); const w = 1 - u - v;
  const at = (wrapped(Math.round(a[4] * w + b[4] * u + c[4] * v), height) * width + wrapped(Math.round(a[3] * w + b[3] * u + c[3] * v), width)) * 4; return [pixels[at], pixels[at + 1], pixels[at + 2]];
}
export const lightOf = color => Math.max(8, light(...color));
/** The same picture of the screen from the other side: every point with left and right exchanged. */
export const mirroredRows = rows => rows.map(row => { const points = row.points.slice(), index = row.index.slice(); for (let i = 0; i < points.length; i += 3) points[i] = -points[i]; for (let t = 0; t < index.length; t += 3) [index[t + 1], index[t + 2]] = [index[t + 2], index[t + 1]]; return {...row, points, index}; });
