// SPDX-License-Identifier: AGPL-3.0-or-later
// Rules of the moving 3D view (mod-editor/motion.js) on a made-up character.
import assert from "node:assert/strict";
import {Actor, Motion, fromAngles, toAngles} from "../mod-editor/motion.js";

const near = (a, b, by = 1e-6) => assert.ok(Math.abs(a - b) < by, `${a} is not ${b}`), all = (a, b, by) => { assert.equal(a.length, b.length); a.forEach((v, i) => near(v, b[i], by)); };
const xyz = ([x, y, z]) => ({x, y, z}), length = v => Math.hypot(...v), apart = (a, b) => length(a.map((v, i) => v - b[i]));

// Angles in the six orders. Order 0 turns about x first, then y, then z.
for (let order = 0; order < 6; order++) for (const angles of [[10, -20, 30], [-75, 60, 80], [0, 0, 0]]) all(toAngles(fromAngles(angles, order), order), angles, 1e-9);
{ const s = Math.SQRT1_2; all(fromAngles([90, 90, 0], 0), [.5, .5, -.5, .5], 1e-9); all(fromAngles([0, 0, 90], 3), [0, 0, s, s], 1e-9); }

// A motion: one curve of keys, two sampled ones, a constant, and shapes of a face.
const words = rows => { const out = []; for (const [time, keys] of rows) { const f = new Float32Array([time]); out.push(new Uint32Array(f.buffer)[0], keys.length); for (const [index, ...numbers] of keys) out.push(index, ...new Uint32Array(new Float32Array(numbers).buffer)); } return out; };
const clip = (rows, keyed, dense, fixed, stop) => ({type: "AnimationClip", value: {m_ClipBindingConstant: {genericBindings: rows}, m_MuscleClip: {m_StopTime: stop, m_Clip: {data: {m_StreamedClip: {data: words(keyed), curveCount: 1}, m_DenseClip: dense, m_ConstantClip: {data: fixed}}}}}});
const nothing = {m_CurveCount: 0, m_SampleArray: [], m_FrameCount: 0, m_BeginTime: 0, m_SampleRate: 30}, bundle = objects => ({assets: [{objects, read: object => object.value}]});
{ const muscle = attribute => ({typeID: 95, attribute, customType: 8}), motion = new Motion(bundle([clip([muscle(42), muscle(50), muscle(13), muscle(61)], [[-Infinity, [[0, 0, 0, 0, 1]]], [1, [[0, 0, 0, 2, 1]]]], {m_CurveCount: 2, m_SampleArray: [0, 10, 1, 20], m_FrameCount: 2, m_BeginTime: 0, m_SampleRate: 1}, [7], 2),
    clip([{typeID: 137, attribute: 99, customType: 20}, {typeID: 137, attribute: 98, customType: 20}], [[0, [[0, 0, 0, 100, 0]]]], nothing, [0], 1)]));
  assert.equal(motion.length, 2); const m = motion.muscles(1.5); all([m[42], m[50], m[13], m[61], m[43]], [2, 1, 20, 7, 0]); near(motion.muscles(.25)[42], 1); near(motion.muscles(.25)[50], .25); assert.deepEqual([...motion.shapes(.5)], [[99, 50]]); assert.equal(motion.shapes(0).size, 0);
  assert.throws(() => new Motion(bundle([])), /motion_unsupported/); }

// A person with arms stretched out, made of bones only.
const SKELETON = [["Hips", "", [0, 1, 0]], ["Spine", "Hips", [0, .1, 0]], ["Spine1", "Spine", [0, .1, 0]], ["Spine2", "Spine1", [0, .1, 0]], ["Neck", "Spine2", [0, .15, 0]], ["Head", "Neck", [0, .1, 0]],
  ...[["Left", -1], ["Right", 1]].flatMap(([side, s]) => [[side + "UpLeg", "Hips", [s * .1, -.05, 0]], [side + "Leg", side + "UpLeg", [0, -.4, 0]], [side + "Foot", side + "Leg", [0, -.45, 0]], [side + "Shoulder", "Spine2", [s * .03, .1, 0]], [side + "Arm", side + "Shoulder", [s * .1, 0, 0]], [side + "ForeArm", side + "Arm", [s * .2, 0, 0]], [side + "Hand", side + "ForeArm", [s * .2, 0, 0]]])];
const makeModel = (rows, scripts = []) => { const names = ["root", ...rows.map(row => row[0])], ids = new Map(names.map((name, i) => [name, BigInt(i + 1)])), bones = new Map(names.map((name, i) => { const [, parent, place, turn] = rows[i - 1] ?? ["", "", [0, 0, 0]]; return [ids.get(name), {id: ids.get(name), name, parent: i ? ids.get(parent || "root") : 0n, p: xyz(place), q: turn ? {x: turn[0], y: turn[1], z: turn[2], w: turn[3]} : {x: 0, y: 0, z: 0, w: 1}, s: {x: 1, y: 1, z: 1}}]; }));
  const list = scripts.map(([kind, bone, value], i) => ({id: 900n + BigInt(i), kind, bone, value: {m_Enabled: 1, ...value}})); return {ids, bones, byName: new Map([...bones.values()].map(bone => [bone.name, bone])), scripts: list, owners: new Map(list.map(row => [row.id, row.bone])), swayOf: row => row.value}; };
// The muscles of the T-pose. The feet stand where they are, as a share of the height of the hips.
const standing = () => { const m = new Float64Array(137), set = (at, value) => { m[42 + at] = value; }; m[8] = 1; m[13] = 1; for (const [at, s] of [[14, -1], [21, 1]]) { m[at] = s * .1; m[at + 1] = -1; m.set([-.5, .5, -.5, .5], at + 3); } // The sole of each foot is on the floor.
  set(3, 2 / 40); set(6, -5 / 20); for (const [leg, arm] of [[21, 37], [29, 46]]) { set(leg, 26 / 50); set(leg + 3, 83 / 80); set(leg + 5, 2.9 / 50); set(arm + 2, 38.7 / 100); set(arm + 3, 29.5 / 100); set(arm + 5, 79.5 / 80); } return m; };
{ const model = makeModel(SKELETON), actor = new Actor([["body", model], ["hair", makeModel([["Tip", "", [0, .2, 0]]])]]), before = new Map(actor.nodes.map(node => [node.name, node.place])); assert.equal(actor.named.get("Tip").place[1], before.get("Head")[1] + .2);
  actor.pose(standing()); actor.finish(0); for (const node of actor.nodes) if (node.name !== "root") all(node.place, before.get(node.name), 1e-6); all(actor.facing("Head")[0], [0, 0, 1], 1e-6);
  const up = standing(); up[42 + 39] = 1; actor.pose(up); actor.finish(0); const arm = actor.named.get("LeftForeArm"), above = actor.named.get("LeftArm"); assert.ok(arm.place[1] > above.place[1] + .15); near(apart(arm.place, above.place), .2); // The left arm goes up, by the bone's own length.
  const turned = standing(); turned.set([0, Math.SQRT1_2, 0, Math.SQRT1_2], 10); actor.pose(turned); actor.finish(0); all(actor.facing("Head")[0], [1, 0, 0], 1e-6); near(actor.named.get("LeftFoot").place[2], .1); near(actor.named.get("LeftFoot").place[1], .1);
  const [bone] = [model.bones.get(model.ids.get("LeftHand"))], mesh = {bones: [bone.id, 77n], bind: [[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, ...before.get("LeftHand").map(v => -v), 1], [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]]}; actor.still(); actor.finish(0); all([...actor.matrices("body", mesh)].slice(0, 16), [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], 1e-6); }

// A helper bone follows a share of the angles of its joint, within its limits.
{ const helper = {_referenceBone: {m_PathID: 0n}, _referenceActorBoneName: "LeftForeArm", _transformType: 1, _axisType: 1, _coefficient: -.5, _min: -20, _max: 180, _useAxisMask: 0, _axisData: [], _rotationOrder: 1, _useCustomOutput: 0, _lispText: ""}, model = makeModel([...SKELETON, ["LeftForeArm_H", "LeftForeArm", [0, 0, 0]]], [["VLActorExpressionBone", "LeftForeArm_H", helper]]), actor = new Actor([["body", model]]), at = name => actor.named.get(name);
  for (const [angle, wanted] of [[30, -15], [90, -20]]) { actor.still(); at("LeftForeArm").q = fromAngles([0, angle, 0], 1); actor.finish(0); all(toAngles(at("LeftForeArm_H").q, 1), [0, wanted, 0], 1e-6); } }

// A ribbon: it hangs still, swings after a move, keeps its length and its limits, and stays out of a body.
const swing = (more = {}) => ({damping: .4, stiffness: .02, spring: .8, mass: 1, dynamicCollider: {type: 0, collisionMask: -1, vector3_A: xyz([0, 0, 0]), vector3_B: xyz([0, 0, 0]), float_A: .02, float_B: .02}, limitInfo: {useLimit: 0, axisX: {x: 0, y: 0}, axisY: {x: 0, y: 0}, axisZ: {x: 0, y: 0}}, referenceLimitInfo: {bone: {m_PathID: 0n}, min: xyz([0, 0, 0]), max: xyz([0, 0, 0])}, ...more});
const ribbon = (more, scripts = []) => { const names = ["A", "B", "C_End"], actor = new Actor([["body", makeModel([...SKELETON, ["A", "Hips", [0, 0, .1]], ["B", "A", [0, -.1, 0]], ["C_End", "B", [0, -.1, 0]]], [...names.map(name => ["ActorSwingDynamicBone", name, swing(more)]), ...scripts])]]); actor.move = (steps, shift = 0) => { actor.still(); const hips = actor.named.get("Hips"); hips.p = [shift, 1, 0]; actor.finish(steps); return actor.named.get("C_End").place; }; return actor; };
{ const actor = ribbon({}), rest = actor.move(60); all(actor.move(1), rest, 1e-5); const lag = actor.move(1, .2); assert.ok(lag[0] < .15 && lag[0] > rest[0]); for (const [a, b] of [["A", "B"], ["B", "C_End"]]) near(apart(actor.named.get(a).place, actor.named.get(b).place), .1); all(actor.move(240, .2), [rest[0] + .2, rest[1], rest[2]], 1e-3); }
{ const limit = {useLimit: 1, axisX: {x: -5, y: 5}, axisY: {x: -5, y: 5}, axisZ: {x: -5, y: 5}}, actor = ribbon({limitInfo: limit}); actor.move(30); actor.move(1, .3); for (const angle of toAngles(actor.named.get("A").q, 4)) assert.ok(Math.abs(angle) < 5.0001); }
{ const body = {staticCollider: {type: 1, collisionMask: -1, vector3_A: xyz([0, -.1, .12]), vector3_B: xyz([0, .3, 0]), float_A: .05, float_B: .05}}, free = ribbon({}).move(120), actor = ribbon({}, [["ActorSwingStaticBone", "Hips", body]]), held = actor.move(120); assert.ok(apart(free, held) > .02); assert.ok(length([held[1] - .9, held[2] - .12]) > .068); // The line of the body runs along x.
  body.staticCollider.type = 4; all(ribbon({}, [["ActorSwingStaticBone", "Hips", body]]).move(120), free, 1e-9); }
{ const [same, edited] = [ribbon({}), ribbon({})]; for (const actor of [same, edited]) { actor.move(40); actor.move(2, .1); } edited.renew(); all(edited.move(1, .1), same.move(1, .1), 1e-9); } // An edit goes on from the present swing.
// The breasts swing like a bone with its end; turned off, they stay where the body holds them.
{ const rows = [...SKELETON, ["LeftBust1_S", "Spine2", [-.05, 0, .08]], ["LeftBust2_S_End", "LeftBust1_S", [0, 0, .06]]], id = name => BigInt(["root", ...rows.map(row => row[0])].indexOf(name) + 1), limit = {useLimit: 1, axisX: {x: -20, y: 20}, axisY: {x: -20, y: 20}, axisZ: {x: -20, y: 20}};
  const chest = on => { const actor = new Actor([["body", makeModel(rows, [["ActorSwingBreastBone", "Spine2", {m_Enabled: on, damping: .3, stiffness: .02, spring: 1, limitInfo: limit, leftBreast: {m_PathID: id("LeftBust1_S")}, leftBreastEnd: {m_PathID: id("LeftBust2_S_End")}}]])]]), hips = actor.named.get("Hips"), offset = () => { const [a, b] = ["LeftBust2_S_End", "Spine2"].map(name => actor.named.get(name).place); return a.map((v, i) => v - b[i]); };
    const move = (steps, shift) => { actor.still(); hips.p = [shift, 1, 0]; actor.finish(steps); return offset(); }, rest = move(60, 0); return apart(move(1, .2), rest); };
  assert.ok(chest(1) > 1e-3); assert.ok(chest(0) < 1e-9); }
console.log("motion rules hold");
