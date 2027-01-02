// SPDX-License-Identifier: AGPL-3.0-or-later
// Painting on the model and pictures with more room; tests/test_mod_editor.py runs it.
import assert from "node:assert/strict";
import {decodeImage} from "../mod-editor/astc.js";
import {Stroke, colorAt, mirroredRows, replay, shadeOf, weight} from "../mod-editor/brush.js";
import {Bundle} from "../mod-editor/bundle.js";
import {screenOf} from "../mod-editor/cut.js";
import {band, bandsOf, larger} from "../mod-editor/grow.js";
import {Model, pictures} from "../mod-editor/model.js";
import {build} from "../mod-editor/worker.js";
import {outfit} from "./made_up_outfit.mjs";

// A wall of 2 by 2 metres two metres away, seen on 100 by 100 pixels: one pixel is two centimetres, one texel of its picture (128) a bit less.
const SIZE = 128, EYE = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0], quad = (x0, y0, x1, y1, z0, z1 = z0) => Float32Array.of(x0, y0, z0, x1, y0, z1, x1, y1, z1, x0, y1, z0), two = Uint32Array.of(0, 2, 1, 0, 3, 2); // The side that faces the viewer.
const wall = (points, uv = [0, 0, 1, 0, 1, 1, 0, 1]) => ({count: 4, positions: points, uv: Float32Array.from(uv), parts: [two]}), picture = (r, g, b) => { const out = new Uint8ClampedArray(SIZE * SIZE * 4); for (let i = 0; i < out.length; i += 4) out.set([r, g, b, 255], i); return out; };
const look = (...walls) => screenOf(walls.map(([layer, mesh, points]) => ({layer, mesh, points, index: two})), EYE, 100, 100), texture = {name: "col", width: SIZE, height: SIZE}, at = (pixels, x, y) => [...pixels.subarray((y * SIZE + x) * 4, (y * SIZE + x) * 4 + 3)];
const paint = (style, meshes, path, screens, plain = picture(200, 200, 200), pixels = plain.slice()) => { const stroke = new Stroke({mode: "brush", color: [10, 20, 30], by: 1, size: 10, soft: 0, ...style}, meshes, () => [{texture, pixels: () => pixels, plain}]); for (const [x, y] of path) stroke.to(x, y, screens, "body"); return {stroke, pixels}; };
const front = quad(-1, -1, 1, 1, 2), flat = wall(front), [screen] = [look(["body", 0, front])]; assert.ok(screen.ids[50 * 100 + 50] >= 0);
// The wall fills the middle half of the screen: pixel 25 to 75. So the texel of a pixel is (pixel - 25) / 50 * 128, and rows count from below.
const texel = (x, y) => [Math.floor((x - 25) / 50 * SIZE), Math.floor((75 - y) / 50 * SIZE)];

// One dab is a disc; what is beyond it stays. A second time over the same place adds nothing within a stroke.
{ const {pixels, stroke} = paint({}, [flat], [[50, 50]], [screen]); assert.deepEqual(at(pixels, ...texel(50, 50)), [10, 20, 30]); assert.deepEqual(at(pixels, ...texel(57, 50)), [10, 20, 30]); assert.deepEqual(at(pixels, ...texel(50, 61)), [200, 200, 200]); assert.deepEqual(at(pixels, ...texel(58, 58)), [200, 200, 200]);
  let count = 0; for (let i = 0; i < pixels.length; i += 4) if (pixels[i] < 105) count++; assert.ok(Math.abs(count / (Math.PI * (10 / 50 * SIZE) ** 2) - 1) < .06, `${count}`);
  const half = paint({by: .5}, [flat], [[50, 50], [52, 50], [50, 50]], [screen]); assert.deepEqual(at(half.pixels, ...texel(50, 50)), [105, 110, 115]); const [news] = half.stroke.news(); assert.ok(news.box[0] > 0 && news.box[2] < SIZE - 1); assert.deepEqual(half.stroke.news(), []);
  // It can be taken back and brought again, to the byte.
  const record = stroke.record(), now = pixels.slice(), back = pixels.slice(); replay(record.col, back, 1); assert.deepEqual(back, picture(200, 200, 200)); replay(record.col, back, 2); assert.deepEqual(back, now); assert.ok(weight(record) < 64 * 64 * 8 * 5); }
// A fast finger leaves a line, not dots; a soft edge fades; a brush finer than a texel still paints.
{ const line = paint({size: 3}, [flat], [[30, 40], [70, 60]], [screen]).pixels; for (const [x, y] of [[40, 45], [50, 50], [61, 55.5]]) assert.deepEqual(at(line, ...texel(x, y)), [10, 20, 30], `${x}`); assert.deepEqual(at(line, ...texel(50, 40)), [200, 200, 200]);
  const soft = paint({soft: 1}, [flat], [[50, 50]], [screen]).pixels, [near, middle, far] = [51, 55, 59].map(x => at(soft, ...texel(x, 50))[0]); assert.ok(near < middle && middle < far && near < 30 && far > 170); const fine = paint({size: .05}, [flat], [[50, 50]], [screen]); assert.ok(fine.stroke.record()); }
// What stands in front keeps the brush off, also when it belongs to another file; and nothing outside the layer is painted.
{ const before = quad(-.5, -1, 0, 1, 1.5), hidden = look(["body", 0, front], ["hair", 0, before]), {pixels} = paint({}, [flat], [[50, 50]], [hidden]); assert.deepEqual(at(pixels, ...texel(54, 50)), [10, 20, 30]); assert.deepEqual(at(pixels, ...texel(46, 50)), [200, 200, 200]);
  assert.equal(paint({}, [flat], [[40, 50]], [look(["hair", 0, front])]).stroke.record(), null); assert.equal(paint({}, [flat], [[5, 5]], [screen]).stroke.record(), null); }
// A wall that runs away from the viewer: the place of a texel on the screen follows its distance.
{ const away = quad(-1, -1, 1, 1, 2, 6), screen = look(["body", 0, away]), x3 = .25, z = 2 + 4 * (x3 + 1) / 2, x = (x3 / z + 1) / 2 * 100, {pixels} = paint({size: 2}, [wall(away)], [[x, 50]], [screen]); assert.deepEqual(at(pixels, Math.floor((x3 + 1) / 2 * SIZE), SIZE / 2), [10, 20, 30]); assert.deepEqual(at(pixels, Math.floor((x3 + .3 + 1) / 2 * SIZE), SIZE / 2), [200, 200, 200]); }
// The other side of the body at the same time.
{ const {pixels} = paint({size: 4}, [flat], [[40, 50]], [screen, screenOf(mirroredRows(screen.rows), EYE, 100, 100)]); for (const x of [40, 60]) assert.deepEqual(at(pixels, ...texel(x, 50)), [10, 20, 30]); assert.deepEqual(at(pixels, ...texel(50, 50)), [200, 200, 200]); }
// The eraser brings the original, light and dark can stay, and a place past the edge of a picture is its other end.
{ const plain = picture(200, 200, 200), pixels = picture(0, 90, 0), {pixels: out} = paint({mode: "erase"}, [flat], [[50, 50]], [screen], plain, pixels); assert.deepEqual(at(out, ...texel(50, 50)), [200, 200, 200]); assert.deepEqual(at(out, ...texel(70, 70)), [0, 90, 0]);
  const cloth = picture(100, 100, 100); for (let y = 0; y < SIZE; y++) for (let x = 64; x < SIZE; x++) cloth.set([50, 50, 50], (y * SIZE + x) * 4); const stroke = new Stroke({mode: "brush", color: [120, 60, 20], by: 1, size: 20, soft: 0, tone: true}, [flat], () => [{texture, pixels: () => cloth, plain: cloth}]); stroke.tone = 100; stroke.to(50, 50, [screen], "body"); assert.deepEqual(at(cloth, 50, 64), [120, 60, 20]); assert.deepEqual(at(cloth, 80, 64), [60, 30, 10]);
  const tiled = wall(front, [1, 0, 2, 0, 2, 1, 1, 1]); assert.deepEqual(at(paint({}, [tiled], [[50, 50]], [screen]).pixels, ...texel(50, 50)), [10, 20, 30]); }
// Whole triangles, with their colour against the cloth as a whole.
{ const cloth = picture(80, 80, 80), stroke = new Stroke({mode: "fill", color: [100, 50, 10], by: 1, tone: true}, [flat], () => [{texture, pixels: () => cloth, plain: cloth}]); stroke.fill(0, [0]); assert.deepEqual(at(cloth, 100, 20), [100, 50, 10]); assert.deepEqual(at(cloth, 20, 100), [80, 80, 80]); }
{ const pixels = picture(1, 2, 3); pixels.set([9, 8, 7], (texel(60.2, 39.8)[1] * SIZE + texel(60.2, 39.8)[0]) * 4); const read = () => ({texture, pixels}); assert.deepEqual(colorAt(screen, 60.2, 39.8, "body", [flat], read), [9, 8, 7]); assert.deepEqual(colorAt(screen, 40, 40, "body", [flat], read), [1, 2, 3]); assert.equal(colorAt(screen, 5, 5, "body", [flat], read), null); assert.equal(colorAt(screen, 50, 50, "hair", [flat], read), null); }
// The shade follows the lit side where that was painted, also when it is a smaller picture; it can be taken back as well.
for (const size of [SIZE, SIZE / 2]) { const {stroke} = paint({}, [flat], [[50, 50]], [screen]), shade = new Uint8ClampedArray(size * size * 4).fill(90), was = shade.slice(), part = shadeOf(stroke.record().col, {texture: {name: "sdw", width: size, height: size}, pixels: shade}, ({next, base, shade}) => shade.map((v, i) => next[i] === base[i] ? v : next[i] >> 1)), [x, y] = texel(50, 50).map(v => Math.floor(v * size / SIZE));
  assert.deepEqual([...shade.subarray((y * size + x) * 4, (y * size + x) * 4 + 3)], [5, 10, 15]); assert.deepEqual([...shade.subarray(0, 3)], [90, 90, 90]); const now = shade.slice(); replay(part, shade, 1); assert.deepEqual(shade, was); replay(part, shade, 2); assert.deepEqual(shade, now); }

// A larger picture: plain colour stays plain, a slope stays even, an edge stays an edge, and bands are parts of the whole.
{ const plain = larger(picture(7, 130, 250), SIZE, SIZE, 2); assert.equal(plain.length, SIZE * SIZE * 16); for (let i = 0; i < plain.length; i += 4) assert.ok(plain[i] === 7 && plain[i + 1] === 130 && plain[i + 2] === 250 && plain[i + 3] === 255);
  const slope = new Uint8ClampedArray(16 * 16 * 4).map((_, i) => (i >> 2) % 16 * 10), big = larger(slope, 16, 16, 4); for (let x = 8; x < 52; x++) assert.ok(Math.abs(big[(30 * 64 + x) * 4] - ((x + .5) / 4 - .5) * 10) <= 1); assert.deepEqual(larger(slope, 16, 16, 4, 20, 31), big.slice(20 * 64 * 4, 31 * 64 * 4)); }
{ const raw = outfit(), model = new Model(new Bundle(raw.slice())), [{base, shade}] = pictures(model), old = base.raw.slice(), {width, height, block} = base, make = (recipe, images = {}, more = {}) => new Model(new Bundle(build({recipe: {v: 1, kind: "body", asset: "aa-idol-00", colors: [], ...recipe}, files: {original: raw.slice(), ...more}, images, platform: "android", bodies: {}})[0][1]));
  for (const by of [2, 4]) { const [now] = pictures(make({size: {[base.name]: by}})), levels = Math.log2(by); assert.deepEqual([now.base.width, now.base.height, now.base.levels.length], [width * by, height * by, base.levels.length + levels]); assert.deepEqual(now.base.raw.slice(-old.length), old); if (shade) assert.equal(now.shade.width, shade.width * by);
    const pixels = decodeImage(now.base.levels[0].raw, width * by, height * by, block, block), want = larger(decodeImage(base.levels[0].raw, width, height, block, block), width, height, by); let sum = 0; pixels.forEach((v, i) => { sum += Math.abs(v - want[i]); }); assert.ok(sum / pixels.length < 6, `${sum / pixels.length}`); }
  // Bands from other workers give the same file, and a picture in the new size goes in.
  const jobs = bandsOf(base, 2, 1), bands = jobs.map(band), all = new Uint8Array(bands.reduce((sum, part) => sum + part.length, 0)); let to = 0; for (const part of bands) { all.set(part, to); to += part.length; } const [one] = pictures(make({size: {[base.name]: 2}}, {}, {grown: {[base.name]: all}})), [other] = pictures(make({size: {[base.name]: 2}})); assert.ok(jobs.length > 1); assert.deepEqual(one.base.raw, other.base.raw);
  const red = new Uint8ClampedArray(width * height * 16).map((_, i) => [200, 30, 30, 255][i % 4]), [painted] = pictures(make({size: {[base.name]: 2}}, {[base.name]: red})); assert.deepEqual([...decodeImage(painted.base.levels[0].raw, width * 2, height * 2, block, block).subarray(0, 3)], [200, 30, 30]); assert.deepEqual([...decodeImage(painted.base.levels[1].raw, width, height, block, block).subarray(0, 3)], [200, 30, 30]); }
