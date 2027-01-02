// SPDX-License-Identifier: AGPL-3.0-or-later
// Expressions, glances and the blush that stays; tests/test_mod_editor.py runs it.
import assert from "node:assert/strict";
import {BLUSHES, GLANCES, MOODS, blushed, glance, shapesOf} from "../mod-editor/face.js";

// A flat face of 16 by 16 texels before which two sheets lie, folded away until their shapes are on, and a mouth behind it with the same picture.
const picture = (name, color, size = 16) => ({name, width: size, height: size, block: 4, pixels: new Uint8ClampedArray(size * size * 4).map((_, i) => color[i % 4])});
const skin = {name: "m_fce", slots: {_BaseMap: picture("col", [240, 220, 200, 255]), _ShadeMap: picture("sdw", [200, 150, 140, 255])}}, rouge = {name: "m_rge", slots: {_BaseMap: picture("flp", [128, 97, 96, 255]), _ShadeMap: picture("flp_sdw", [250, 138, 135, 66])}};
for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) rouge.slots._BaseMap.pixels[(y * 16 + x) * 4 + 3] = x < 8 ? 255 : 0; // Dense on the left half of its picture.
const quad = (x0, y0, x1, y1, z) => [x0, y0, z, x1, y0, z, x1, y1, z, x0, y1, z], uvs = (x0, y0, x1, y1) => [x0, y0, x1, y0, x1, y1, x0, y1], two = Uint32Array.of(0, 1, 2, 0, 2, 3);
const mesh = (name, materials, positions, uv, parts, channels = []) => ({name, materials, count: positions.length / 3, positions: Float32Array.from(positions), uv: Float32Array.from(uv), parts, shapes: {channels}});
const names = {parts_001: 11, parts_002: 12, parts_003: 13, parts_004: 14, eye_002: 21, mouth_004: 31, brow_001: 41}, channel = name => ({name: "b_x." + name, nameHash: names[name]});
const head = mesh("Geo_Head", [skin], quad(0, 0, 1, 1, 0), uvs(0, 0, 1, 1), [two]), mouth = mesh("Geo_Mouth", [skin], quad(0, 0, 1, .2, -.1), uvs(0, 0, 1, .2), [two], [channel("mouth_004")]), eye = mesh("Geo_Eye", [{name: "m_eye", slots: {}}], quad(0, 0, 1, 1, 0), uvs(0, 0, 1, 1), [two], [channel("eye_002")]);
const sheets = mesh("Geo_Parts", [rouge], [...quad(0, 0, 0, 0, 0), ...quad(0, 0, 0, 0, 0)], [...uvs(0, 0, 1, 1), ...uvs(0, 0, 1, 1)], [Uint32Array.of(...two, ...two.map(i => i + 4))], Object.keys(names).slice(0, 4).map(channel));
const SPREAD = {12: [quad(.25, .25, .5, .5, 1), quad(.5, .25, .75, .5, 1)], 13: [quad(0, .25, .5, .5, 1), quad(.5, .25, 1, .5, 1)], 14: [quad(0, .25, 1, .5, 1), quad(0, .25, 1, .5, 1)]};
const model = {meshes: [mouth, head, eye, sheets], materials: [skin, rouge], mold: (own, strengths) => { assert.equal(own, sheets); assert.equal(strengths.get(11), 100); const [kind] = [...strengths.keys()].filter(key => key !== 11); return Float32Array.from(SPREAD[kind].flat()); }};
const read = texture => texture.pixels, at = (pixels, x, y) => [...pixels.subarray((y * 16 + x) * 4, (y * 16 + x) * 4 + 4)], close = (a, b, by = 2) => a.forEach((v, i) => assert.ok(Math.abs(v - b[i]) <= by, `${a} is not ${b}`));

assert.deepEqual(blushed(model, {kind: "cheeks", by: 0}, read), []); assert.deepEqual(blushed({...model, meshes: [head]}, {kind: "cheeks", by: 1}, read), []);
{ const [lit, shade] = blushed(model, {kind: "cheeks", by: 1}, read); assert.deepEqual([lit.texture, shade.texture], [skin.slots._BaseMap, skin.slots._ShadeMap]); assert.equal(lit.before, skin.slots._BaseMap.pixels);
  // In full strength it has the colour that the game's shader gives the sheet: twice the picture in the light, the other picture in the shade.
  close(at(lit.after, 4, 5), [255, 194, 192, 255]); close(at(shade.after, 4, 5), [250, 138, 135, 255]); close(at(lit.after, 9, 5), [255, 194, 192, 255]); // Both cheeks.
  for (const [x, y] of [[7, 5], [4, 1], [4, 9], [1, 5], [14, 5]]) assert.deepEqual(at(lit.after, x, y), [240, 220, 200, 255], `${x} ${y}`); assert.deepEqual(at(lit.before, 4, 5), [240, 220, 200, 255]); } // Nothing where it is clear, and the picture that was read stays.
// Wider, weaker, stronger and in another colour. Light is mixed, so half of it is brighter than the middle of the numbers.
{ const [lit] = blushed(model, {kind: "wide", by: .5, color: [0, 0, 0]}, read); close(at(lit.after, 1, 5), [176, 161, 146, 255], 3); close(at(blushed(model, {kind: "wide", by: 2}, read)[0].after, 1, 5), [255, 194, 192, 255]); }
// Two sheets over each other add up, as the game draws both.
close(at(blushed(model, {kind: "all", by: .5, color: [0, 0, 0]}, read)[0].after, 2, 5), [129, 118, 106, 255], 3);
// The skin is made of several meshes, and the inside of the mouth has the same picture: only what is in front is painted, each in its own place of the picture.
{ const before = SPREAD[12]; SPREAD[12] = [quad(0, 0, 1, .2, 1)]; mouth.uv.set(uvs(0, .8, 1, 1)); const own = blushed(model, {kind: "cheeks", by: 1}, read)[0].after; close(at(own, 2, 1), [255, 194, 192, 255]); assert.deepEqual(at(own, 2, 14), [240, 220, 200, 255]); // Hidden by the head.
  const apart = {...head, positions: Float32Array.from(quad(0, .3, 1, 1, 0))}, open = blushed({...model, meshes: [mouth, apart, sheets]}, {kind: "cheeks", by: 1}, read)[0].after; close(at(open, 2, 14), [255, 194, 192, 255]); assert.deepEqual(at(open, 2, 6), [240, 220, 200, 255]); SPREAD[12] = before; }

// Expressions are names of shapes; a face has them under hashes, in several meshes.
assert.deepEqual([...shapesOf(model, MOODS.laugh)].sort((a, b) => a[0] - b[0]), [[21, 100], [31, 100]]); assert.equal(shapesOf(model, []).size, 0);
for (const row of Object.values(MOODS)) if (row) for (const name of row) assert.match(name, /^(eye|mouth|brow|iris|parts)_\d{3}$/); assert.equal(MOODS.motion, null); assert.ok(Object.values(BLUSHES).every(name => name in names));
// Both eyes look the same way: out for one is in for the other.
{ const pose = new Float64Array(137).fill(.5); glance(pose, GLANCES.left); assert.equal(pose[58], -pose[60]); assert.ok(pose[58] < 0); assert.equal(pose[57], 0); assert.equal(pose[59], 0); assert.equal([...pose].filter(v => v !== .5).length, 4); glance(pose, GLANCES.up); assert.ok(pose[57] > 0 && pose[57] === pose[59]); }
