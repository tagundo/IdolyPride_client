// SPDX-License-Identifier: AGPL-3.0-or-later
// Girths that grow as the bodies of the idols differ, on a made-up figure; tests/test_mod_editor.py runs it.
import assert from "node:assert/strict";
import {grow, held, limitOf} from "../mod-editor/figure.js";
import {standing} from "../mod-editor/body.js";
import {ownerOf, times} from "../mod-editor/model.js";

const near = (a, b, by) => assert.ok(Math.abs(a - b) < by, `${a} is not ${b}`), turned = ([x, y, z, w], [a, b, c]) => { const p = 2 * (y * c - z * b), q = 2 * (z * a - x * c), r = 2 * (x * b - y * a); return [a + w * p + y * r - z * q, b + w * q + z * p - x * r, c + w * r + x * q - y * p]; };
const JOINTS = [["Hips", null, 0, .84, 0], ["Spine", "Hips", 0, .9, 0], ["Spine1", "Spine", 0, .98, 0], ["Spine2", "Spine1", 0, 1.05, 0], ["LeftBust1_S", "Spine2", .05, 1.075, .05], ["Head", "Spine2", 0, 1.4, 0], ["LeftUpLeg", "Hips", .07, .8, 0], ["LeftLeg", "LeftUpLeg", .07, .43, 0], ["LeftBackSkirt1_S", "Hips", .03, .9, -.1], ["LeftBackSkirt2_S", "LeftBackSkirt1_S", .03, .8, -.12], ["LeftBackSkirt3_S", "LeftBackSkirt2_S", .03, .6, -.12]];
/** Rings of 24 points on the bones at these heights: the front is number 0, the left side 6, the back 12. */
function figure(rings) {
  const at = new Map(JOINTS.map(([name, , ...p]) => [name, p])), bones = new Map(JOINTS.map(([name, up, ...p], id) => [id, {id, name, parent: up === null ? -1 : JOINTS.findIndex(row => row[0] === up), p: Object.fromEntries(["x", "y", "z"].map((axis, i) => [axis, p[i] - (up ? at.get(up)[i] : 0)])), q: {x: 0, y: 0, z: 0, w: 1}}]));
  const world = () => { const out = new Map(), walk = bone => { if (out.has(bone.id)) return out.get(bone.id); const up = bones.get(bone.parent), own = [bone.q.x, bone.q.y, bone.q.z, bone.q.w], p = [bone.p.x, bone.p.y, bone.p.z], from = up && walk(up), q = up ? times(from.q, own) : own, place = up ? turned(from.q, p).map((v, i) => v + from[12 + i]) : p, m = [...turned(q, [1, 0, 0]), 0, ...turned(q, [0, 1, 0]), 0, ...turned(q, [0, 0, 1]), 0, ...place, 1]; m.q = q; out.set(bone.id, m); return m; }; for (const bone of bones.values()) walk(bone); return out; };
  const positions = [], joints = [], weights = []; for (const [name, y, radius = .1] of rings) for (let k = 0; k < 24; k++) { const a = k / 12 * Math.PI; positions.push(Math.sin(a) * radius, y, Math.cos(a) * radius); joints.push(JOINTS.findIndex(row => row[0] === name), 0, 0, 0); weights.push(1, 0, 0, 0); }
  const mesh = {count: positions.length / 3, positions: Float32Array.from(positions), joints: Float32Array.from(joints), weights: Float32Array.from(weights), bones: JOINTS.map((_, i) => i), bind: JOINTS.map(([, , x, y, z]) => [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, -x, -y, -z, 1])};
  return {bones, byName: new Map([...bones.values()].map(bone => [bone.name, bone])), world, meshes: [mesh], strands: () => [{name: "LeftBackSkirt1_S", kind: "skirt", rows: ["LeftBackSkirt1_S", "LeftBackSkirt2_S", "LeftBackSkirt3_S"].map(bone => ({bone}))}]};
}
const change = (rings, shares, asset = "ktn-idol-02") => { const before = standing(figure(rings)).points, model = figure(rings); grow(model, shares, asset); const after = standing(model).points; return {model, move: (ring, k) => [0, 1, 2].map(r => after[(ring * 24 + k) * 3 + r] - before[(ring * 24 + k) * 3 + r])}; };

// The chest stands out in front and stays as it is at the back; the waist grows to the sides, the hips backwards.
{ const {move} = change([["Spine2", 1.07]], {chest: .1}); assert.ok(move(0, 2)[2] > .015); assert.ok(Math.abs(move(0, 6)[0]) < move(0, 2)[2] * .5); near(Math.hypot(...move(0, 12)), 0, .003); const less = change([["Spine2", 1.07]], {chest: -.1}); near(less.move(0, 2)[2] / move(0, 2)[2], Math.log(.9) / Math.log(1.1), 1e-3); near(move(0, 2)[0], -move(0, 22)[0], 1e-6); near(move(0, 2)[2], move(0, 22)[2], 1e-6); }
{ const {move} = change([["Spine1", .945]], {waist: .1}); assert.ok(move(0, 6)[0] > .006 && move(0, 6)[0] > move(0, 0)[2]); }
{ const {move} = change([["Hips", .83], ["Head", 1.4]], {hip: .1}); assert.ok(-move(0, 12)[2] > .012 && -move(0, 12)[2] > move(0, 0)[2] * 2); assert.deepEqual(move(1, 12).map(Math.abs), [0, 0, 0]); }
// A skirt is pushed out by the hips and falls straight again below; narrower hips only take its seam along.
{ const rings = [["LeftBackSkirt2_S", .75, .12], ["LeftBackSkirt3_S", .55, .12]], {move, model} = change(rings, {hip: .1}); assert.ok(move(0, 12)[2] < -.008); near(move(1, 12)[2], move(0, 12)[2], .002); const {q} = model.byName.get("LeftBackSkirt3_S"); near(q.w, 1, 1e-6); const narrow = change(rings, {hip: -.1}); near(narrow.move(1, 12)[2], narrow.move(0, 12)[2], 1e-6); assert.ok(narrow.move(1, 12)[2] > 0 && narrow.move(1, 12)[2] < -move(1, 12)[2]); }
// A far narrower or wider waist changes from the hips to the chest, not in one ring.
{ const rings = [["Spine", .9], ["Spine1", .94], ["Spine1", .98], ["Spine1", 1.02], ["Spine2", 1.07]]; for (const waist of [-.4, .7]) { const {move} = change(rings, {waist}), width = rings.map((_, i) => move(i, 6)[0]); assert.ok(Math.sign(width[2]) === Math.sign(waist) && Math.abs(width[2]) > .1 * Math.abs(waist) * .75 && Math.abs(width[2]) < .1 * Math.abs(waist) * 1.35, String(width));
    for (let i = 1; i < 5; i++) assert.ok(Math.abs(width[i] - width[i - 1]) < .1 * Math.abs(waist) * .7, String(width)); assert.ok(.1 + width[2] > .05); } }
// Thicker thighs push a skirt out, together with the hips; thinner ones leave it.
{ const rings = [["LeftUpLeg", .69, .07], ["LeftBackSkirt2_S", .75, .12], ["LeftBackSkirt3_S", .55, .12]], thick = change(rings, {thigh: .6}), both = change(rings, {thigh: .6, hip: .1}); assert.ok(thick.move(1, 12)[2] < -.01); assert.ok(both.move(1, 12)[2] < thick.move(1, 12)[2] - .005); near(thick.move(2, 12)[2], thick.move(1, 12)[2], .006);
  const thin = change(rings, {thigh: -.5}); assert.deepEqual(thin.move(1, 12).map(Math.abs), [0, 0, 0]); }
// Beyond what the table was measured for, the trunk grows by the same distance all around: the front stands out no more than the back.
{ for (const [key, rings, small] of [["chest", [["Spine2", 1.07]], .22], ["hip", [["Hips", .8]], .15]]) { const near0 = change(rings, {[key]: small}), far = change(rings, {[key]: .4}), by = k => { const a = near0.move(0, k), b = far.move(0, k), way = [Math.sin(k / 12 * Math.PI), 0, Math.cos(k / 12 * Math.PI)]; return b.reduce((sum, v, r) => sum + (v - a[r]) * way[r], 0); }, all = [2, 6, 10, 12, 18, 22].map(by); all.forEach(v => near(v, all[0], .002)); assert.ok(all[0] > .01, String(all)); assert.ok(Math.abs(change(rings, {[key]: -.3}).move(0, 6)[0]) > .008); } }
{ assert.deepEqual(limitOf("thigh"), [-.7, 1]); const [low, high] = limitOf("chest"), largest = Math.exp(.249) - 1; assert.ok(high >= largest && low <= 1 / (1 + largest) - 1); // Every outfit can be brought to the girth of every wearer by hand.
  assert.equal(held("arm", 9), 1); assert.equal(held("chest", "x"), 0); assert.equal(held("hip", -9), -.3); assert.equal(ownerOf({asset: "hrk-casl-00", donor: "suz-idol-02"}, null), "suz-idol-02"); assert.equal(ownerOf({asset: "hrk-casl-00", donor: "suz-idol-02"}, {}), "hrk-casl-00"); }
// Nothing asked, nothing changed; a skeleton without the joints is left alone.
{ const {move} = change([["Spine2", 1.07]], {chest: 0}); assert.deepEqual(move(0, 0), [0, 0, 0]); const model = figure([["Spine2", 1.07]]), before = model.meshes[0].positions.slice(); model.byName.delete("Spine2"); grow(model, {chest: .1}); assert.deepEqual(model.meshes[0].positions, before); }
console.log("girths hold");
