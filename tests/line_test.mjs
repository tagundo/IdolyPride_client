// SPDX-License-Identifier: AGPL-3.0-or-later
// The width of the outline: what a recipe asks for, and how it gets into the file of an outfit; tests/test_mod_editor.py runs it.
import assert from "node:assert/strict";
import {Bundle} from "../mod-editor/bundle.js";
import {sizeOf, toText} from "../mod-editor/cut.js";
import {putMeshes, sceneOf, toUnity} from "../mod-editor/exchange.js";
import {readGlb, writeGlb} from "../mod-editor/glb.js";
import {graft, mainOf} from "../mod-editor/graft.js";
import {chosenLine, drawnWith, lineWithout, tidied, widthsOf} from "../mod-editor/line.js";
import {Model, halfOf, outlines} from "../mod-editor/model.js";
import {build} from "../mod-editor/worker.js";
import {outfit} from "./made_up_outfit.mjs";

const open = raw => { const model = new Model(new Bundle(raw.slice())); model.reset(); return model; }, raw = outfit({strands: ["LeftFrontSkirt"]}), plain = open(raw), [mesh] = plain.meshes, faces = sizeOf(mesh), near = (a, b, by = 2e-3) => { assert.equal(a.length, b.length); a.forEach((v, i) => assert.ok(Math.abs(v - b[i]) <= by, `${i}: ${v} is not ${b[i]}`)); };
const alpha = m => Array.from({length: m.count}, (_, i) => m.colors[i * 4 + 3]), rgb = m => Array.from({length: m.count * 3}, (_, i) => m.colors[Math.floor(i / 3) * 4 + i % 3]), sets = (...on) => [Uint8Array.from({length: faces}, (_, t) => on.includes(t) ? 1 : 0)];
const made = (line, more = {}) => open(build({recipe: {v: 1, kind: "body", asset: "aa-idol-00", colors: [], line, ...more}, files: {original: raw.slice()}, images: {}, platform: "android", bodies: {}})[0][1]);
assert.ok(faces >= 3 && Math.min(...alpha(mesh)) > .1 && Math.max(...alpha(mesh)) < .3); // So the line of this outfit has room for three times its width.

// Chosen triangles have a width of their own; choosing them again replaces it, and without one they follow the rest.
{ const one = chosenLine(undefined, sets(0, 1), 3); assert.deepEqual(one, {parts: [{by: 3, faces: {0: toText(sets(0, 1)[0])}}]});
  const two = chosenLine({...one, all: .5}, sets(1, 2), 0); assert.deepEqual(two.parts.map(row => row.by), [3, 0]); const widths = widthsOf({line: two}, plain, 0), at = t => [0, 1, 2].map(k => widths[mesh.parts.flatMap(list => [...list])[t * 3 + k]]); assert.deepEqual([at(0), at(1), at(2)], [[3, 3, 3], [0, 0, 0], [0, 0, 0]]);
  assert.deepEqual(chosenLine(two, sets(2), 3).parts.map(row => row.by), [3, 0]); assert.deepEqual(chosenLine(two, sets(0, 1, 2), undefined), {all: .5}); assert.equal(chosenLine(one, sets(0, 1), undefined), undefined); assert.deepEqual(chosenLine(undefined, sets(), 2), undefined);
  assert.equal(tidied({all: 1, parts: []}), undefined); assert.equal(widthsOf({}, plain, 0), null); assert.equal(widthsOf({line: {all: 1}}, plain, 0), null); assert.deepEqual([...drawnWith(mesh.colors, null)], [...mesh.colors]);
  assert.equal(lineWithout(one, plain, () => true), undefined); assert.deepEqual(lineWithout(two, plain, () => false), two); }

// Up to the line of the game the file keeps its form; above it only the numbers of the line get more room, and nothing else changes.
for (const [line, thick] of [[{all: .5}, false], [{all: 0}, false], [{all: 2.5}, false], [{all: 6}, true], [chosenLine({all: .5}, sets(0), 12), true]]) { const {meshes: [now]} = made(line), widths = widthsOf({line}, plain, 0); assert.equal(now.thick, thick); assert.ok(now.mixed);
  near(alpha(now), alpha(mesh).map((v, i) => v * widths[i]), .004); near(rgb(now), rgb(mesh), 3e-4); for (const key of ["positions", "normals", "tangents", "uv", "weights", "joints"]) assert.deepEqual([...now[key]], [...mesh[key]], key); assert.deepEqual(now.parts.map(list => [...list]), mesh.parts.map(list => [...list])); }
assert.deepEqual(alpha(made(undefined).meshes[0]), alpha(mesh));
// A line of another colour in a thicker width: both get into the file.
{ const rule = {from: [200, 40, 40], to: [40, 60, 200], range: .3}, line = {all: 8}, both = made(line, {colors: [rule]}).meshes[0], colour = made(undefined, {colors: [rule]}).meshes[0]; near(rgb(both), rgb(colour), 4e-3); near(alpha(both), alpha(mesh).map(v => v * 8), .004); assert.ok(both.thick); }

// A file with a thick line can be edited again: colours, other widths, parts of other outfits, and a 3D file.
{ const bundle = new Bundle(build({recipe: {v: 1, kind: "body", asset: "aa-idol-00", colors: [], line: {all: 8}}, files: {original: raw.slice()}, images: {}, platform: "android", bodies: {}})[0][1]), thick = bundle.save(), from = open(thick), again = open(build({recipe: {v: 1, kind: "body", asset: "aa-idol-00", baked: true, colors: [], line: {all: .5}}, files: {original: thick.slice()}, images: {}, platform: "android", bodies: {}})[0][1]).meshes[0];
  assert.ok(again.thick); near(alpha(again), alpha(mesh).map(v => v * 4), .004); assert.ok(outlines(from.meshes[0]));
  const other = outfit({name: "mdl_chr_bb-idol-00_body", shade: 3}), part = open(other), wanted = toText(Uint8Array.from({length: sizeOf(mainOf(part))}, () => 1)), into = new Bundle(thick.slice()), plainly = new Bundle(raw.slice()); for (const to of [into, plainly]) graft(to, {raw: other, faces: wanted, place: {}, number: 1});
  const [a, b] = [into, plainly].map(to => mainOf(open(to.save()))); assert.ok(a.thick && !b.thick && a.count > mesh.count); near(alpha(a).slice(mesh.count), alpha(b).slice(mesh.count)); near(alpha(a).slice(0, mesh.count), alpha(mesh).map(v => v * 8), .004); near(a.uv, b.uv, 1e-6); near(a.positions, b.positions, 1e-6); near(a.weights, b.weights, 1e-6);
  const back = new Bundle(thick.slice()), model = new Model(back); model.reset(); putMeshes(model, readGlb(writeGlb(sceneOf("mdl_chr_aa-idol-00_body", model), new Map())).parts); const {meshes: [now]} = open(back.save()); assert.ok(now.thick && now.mixed); near([Math.max(...alpha(now))], [Math.max(...alpha(mesh)) * 8], .004); near([...now.uv].sort(), [...mesh.uv].sort(), 1e-3); }
for (const v of [0, 1, .5, 2.5, 7.75, 20]) { const bits = halfOf(v), e = bits >> 10 & 31, m = bits & 1023; assert.ok(Math.abs((e ? 2 ** (e - 15) * (1 + m / 1024) : m / 1024 * 2 ** -14) - v) < .01); }
