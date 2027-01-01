// SPDX-License-Identifier: AGPL-3.0-or-later
// Rules for carrying an outfit from one body to another (mod-editor/body.js), on made-up bodies.
import assert from "node:assert/strict";
import {bodyFor, commonFiles, compareBodies, standing} from "../mod-editor/body.js";
import {Model} from "../mod-editor/model.js";

const near = (a, b, by = 1e-4) => assert.ok(Math.abs(a - b) < by, `${a} is not ${b}`);
// A round trunk: rings of points around the axis at some distance, hanging on the bones of the spine.
const BONES = [["Hips", "", 0], ["Spine", "Hips", .1], ["Spine1", "Spine", .1], ["Spine2", "Spine1", .1], ["Head", "Spine2", .4], ["FrontShirt1_S", "Spine2", 0]];
function person({chest = 0, layers = [[.1, "Spine2"]], uv = 0}) {
  const model = Object.create(Model.prototype), ids = new Map(["root", ...BONES.map(row => row[0])].map((name, i) => [name, BigInt(i + 1)])), node = (name, parent, y) => ({id: ids.get(name), name, parent: parent === null ? 0n : ids.get(parent || "root"), node: {m_LocalPosition: {x: 0, y, z: 0}, m_LocalRotation: {x: 0, y: 0, z: 0, w: 1}, m_LocalScale: {x: 1, y: 1, z: 1}}});
  model.bones = new Map([node("root", null, 0), ...BONES.map(([name, parent, y], i) => node(name, parent, i ? y : .8))].map(bone => [bone.id, bone])); model.byName = new Map([...model.bones.values()].map(bone => [bone.name, bone])); model.scripts = [];
  const positions = [], places = [], weights = [], joints = [], names = BONES.map(row => row[0]); layers.forEach(([radius, bone], layer) => { for (let h = 0; h < 25; h++) for (let k = 0; k < 48; k++) { const angle = k / 48 * 2 * Math.PI, y = 1 + h * .01, front = Math.max(0, Math.cos(angle)) * Math.exp(-(((h - 12) / 6) ** 2)), r = radius + chest * front; positions.push(r * Math.sin(angle), y, r * Math.cos(angle)); places.push(uv + layer + k / 100, h / 50); weights.push(1, 0, 0, 0); joints.push(names.indexOf(bone), 0, 0, 0); } });
  const faces = layers.flatMap((_, layer) => Array.from({length: 24 * 48}, (_, n) => { const at = (h, k) => (layer * 25 + h) * 48 + k % 48, h = Math.floor(n / 48), k = n % 48; return [at(h, k), at(h + 1, k), at(h, k + 1), at(h, k + 1), at(h + 1, k), at(h + 1, k + 1)]; }).flat());
  model.meshes = [{count: positions.length / 3, parts: [Uint32Array.from(faces)], positions: Float32Array.from(positions), uv: Float32Array.from(places), weights, joints, bones: names.map(name => ids.get(name)), bind: [], normals: null}]; model.reset(); const world = model.world();
  model.meshes[0].bind = model.meshes[0].originalBind = names.map(name => { const m = world.get(ids.get(name)); return [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, -m[12], -m[13], -m[14], 1]; }); model.reset(); return model;
}
const reach = (points, layer, k = 0, h = 12) => points[(layer * 25 * 48 + h * 48 + k) * 3 + 2], worn = (model, wearer, pairs) => { model.reset(); model.fit(wearer); const found = compareBodies(model, pairs); model.reset(); model.fit(wearer); if (found) model.follow(found); return [found, standing(model).points]; };

// Shirt, jacket and a tie on top: all go out with the chest, none through another, and the back stays.
{ const outfit = person({layers: [[.105, "Spine2"], [.125, "Spine2"], [.13, "FrontShirt1_S"]], uv: 10}), wearer = person({chest: .03}), pairs = [[person({}), person({chest: .03})]], [found, points] = worn(outfit, wearer, pairs); assert.equal(found.whole, false);
  near(reach(points, 0) - .105, .029, .003); for (let k = 0; k < 48; k++) for (let h = 0; h < 25; h++) { const at = layer => { const i = (layer * 25 * 48 + h * 48 + k) * 3; return Math.hypot(points[i], points[i + 2]); }; assert.ok(at(1) > at(0) + .012 && at(2) > at(1) + .001, `layers cross at ${k}, ${h}`); } near(points[(12 * 48 + 24) * 3 + 2], -.105, .001); }
// Both own the outfit itself: the result is the wearer's own shape.
{ const other = person({chest: .02}), [found, points] = worn(person({}), other, [[person({}), other]]); assert.equal(found.whole, true); standing(person({chest: .02})).points.forEach((v, i) => near(points[i], v, 1e-6)); }
// The difference of two bodies, on made-up points: each hangs on one bone, and the bones stand still.
{ const one = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], names = ["Spine", "Spine1", "Spine2", "LeftArm"], body = (points, uv) => { const count = points.length, bones = new Map(names.map((name, id) => [id, {id, name, parent: -1, p: {x: 0, y: 0, z: 0}}]));
    return {reset() {}, fit() {}, bones, byName: new Map([...bones.values()].map(bone => [bone.name, bone])), world: () => new Map(names.map((_, id) => [id, [...one.slice(0, 13), id, 0, 1]])), meshes: [{count, parts: [Uint32Array.from({length: Math.max(0, count - 3) * 3}, (_, n) => Math.floor(n / 3) + n % 3)], uv: Float32Array.from(uv ?? points.flatMap((_, i) => [i / 100, .5])), positions: Float32Array.from(points.flatMap(([, ...p]) => p)),
      bones: names.map((_, id) => id), bind: names.map(() => one), joints: Uint8Array.from(points.flatMap(([name]) => [names.indexOf(name), 0, 0, 0])), weights: Float32Array.from(points.flatMap(() => [1, 0, 0, 0]))}]}; };
  const row = (name, out) => Array.from({length: 41}, (_, i) => [name, i / 200, 2, out(i)]), moved = (diff, i) => diff.moves[i * 3 + 2];
  // The wearer's file has another number of points, so that partners are looked for. One point's partner is 6.2 cm away, past the limit: it goes with its neighbours, and did not move at all before.
  const uv = [...Array.from({length: 41}, (_, i) => [i / 100, .5]).flat(), .9, .9], far = body([...row("Spine2", i => i === 20 ? .062 : .058), ["Spine2", 5, 5, 5]], uv), chest = compareBodies(body(row("Spine2", () => 0)), [[body(row("Spine2", () => 0)), far]]);
  assert.equal(chest.whole, true); near(moved(chest, 19), .058); near(moved(chest, 20), .058, 1e-3);
  // A partner on another finger: the one point that would go three centimetres away from all its neighbours goes with them instead.
  const finger = compareBodies(body(row("LeftArm", () => 0)), [[body(row("LeftArm", () => 0)), body([...row("LeftArm", i => i === 20 ? .03 : .001), ["Spine2", 5, 5, 5]], uv)]]); assert.equal(finger.whole, true); near(moved(finger, 20), .001, 1e-3);
  // Where a tenth of the points has no partner the cut is another: a sample of the two bodies, not the outfit itself.
  const other = [...Array.from({length: 41}, (_, i) => [i / 100, i < 37 ? .5 : .1]).flat(), .9, .9]; assert.equal(compareBodies(body(row("Spine2", () => 0)), [[body(row("Spine2", () => 0)), body([...row("Spine2", () => .01), ["Spine2", 5, 5, 5]], other)]]).whole, false);
  // An outfit that the wearer does not have: on the skin the cloth follows the arm, three centimetres off it is a sleeve of one cut for all; on the trunk a jacket follows all the same.
  for (const [name, off] of [["LeftArm", 0], ["Spine2", .01]]) { const diff = compareBodies(body([[name, .1, 2, 0], [name, .1, 2, .03]], [.3, .3, .4, .4]), [[body(row(name, () => 0)), body([...row(name, () => .01), ["Spine2", 5, 5, 5]], uv)]]); near(moved(diff, 0), .01, 1e-4); near(moved(diff, 1), off, 1e-4); } }
// The same name with another cut says nothing about the bodies.
assert.equal(worn(person({uv: 10}), person({chest: .03}), [[person({}), person({chest: .03, uv: 30})]])[0], null);

assert.deepEqual(commonFiles({kind: "body", asset: "b-x-01", donor: "a-idol-02"}), [["mdl_chr_a-idol-02_body", "mdl_chr_b-idol-02_body"], ["mdl_chr_a-mizg-00_body", "mdl_chr_b-mizg-00_body"]]); assert.deepEqual([commonFiles({kind: "body", asset: "a-x-01", donor: "a-y-01"}), commonFiles({kind: "hair", asset: "a-x-01", donor: "b-y-01"}), commonFiles({kind: "body", asset: "a-x-01"})], [[], [], []]);
{ const asked = [], recipe = {kind: "body", asset: "b-x-01", donor: "a-y-01"}, fetchFile = async name => { asked.push(name); if (/b-(y|mizg)/.test(name)) throw new Error("mod_original_unknown"); return name; }; assert.deepEqual(await bodyFor(recipe, fetchFile, async pairs => ({pairs})), {pairs: [["mdl_chr_a-idol-02_body", "mdl_chr_b-idol-02_body"]]}); assert.equal(asked.length, 6);
  assert.equal(await bodyFor(recipe, async () => { throw new Error("mod_original_unknown"); }, assert.fail), null); asked.length = 0; assert.equal((await bodyFor(recipe, async name => { asked.push(name); return name; }, async () => ({whole: true}))).whole, true); assert.equal(asked.length, 2); }
console.log("body rules hold");
