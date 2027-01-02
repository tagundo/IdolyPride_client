// What comes out through the cloth of an outfit, on made-up tubes: an arm, a sleeve over it and a coat over both.
import assert from "node:assert/strict";
import {Covers, DEEP, gather, marksOf, newer, room, sight} from "../mod-editor/pierce.js";
import {widen} from "../mod-editor/room.js";

const ROUND = 24, HIGH = 13, near = (a, b, by = 2e-4) => assert.ok(Math.abs(a - b) < by, `${a} is not ${b}`);
/** ``tubes``: {wide: radius, bone, skin, from, to: heights, inside: a lining that looks the other way}. Every tube is a piece of its own. */
function outfit(tubes) {
  const positions = [], joints = [], weights = [], list = [], triangles = [], pieces = [], of = [];
  tubes.forEach(({wide, bone = 0, skin = false, from = 0, to = .3, inside = false}, number) => { const first = positions.length / 3; let count = 0;
    for (let y = 0; y < HIGH; y++) for (let a = 0; a < ROUND; a++) { const turn = a / ROUND * 2 * Math.PI; positions.push(Math.cos(turn) * wide, from + (to - from) * y / (HIGH - 1), Math.sin(turn) * wide); joints.push(bone, 0, 0, 0); weights.push(1, 0, 0, 0); }
    for (let y = 0; y + 1 < HIGH; y++) for (let a = 0; a < ROUND; a++) { const p = first + y * ROUND + a, q = first + y * ROUND + (a + 1) % ROUND, r = p + ROUND, s = q + ROUND; for (const row of [[p, r, q], [q, r, s]]) { if (inside) row.reverse(); list.push(...row); triangles.push({corners: row, area: 1}); of.push(number); count++; } }
    pieces.push({id: first, triangles: [], area: 2 * Math.PI * wide * (to - from), skin, bone: "LeftArm", on: null, joined: false}); });
  const names = ["LeftArm", "LeftForeArm", "LeftFrontSkirt1_S"], bones = new Map(names.map((name, id) => [id, {id, name}])), mesh = {count: positions.length / 3, positions: Float32Array.from(positions), original: Float32Array.from(positions), joints: Uint16Array.from(joints), weights: Float32Array.from(weights), colors: [1], uv: [1], bones: [0, 1, 2], parts: [Uint32Array.from(list)], pieces: {list: pieces, of: Int32Array.from(of), triangles}};
  return {meshes: [mesh], bones, scripts: []};
}
/** A pose in which each bone stands somewhere else by [x, y, z]. */
const pose = (...moves) => ({matrices: () => { const out = new Float32Array(48); for (let b = 0; b < 3; b++) { const [x, y, z] = moves[b] ?? [0, 0, 0]; out.set([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, y, z, 1], b * 16); } return out; }});
const look = (covers, actor) => { const rows = []; covers.anew(); covers.look(actor, "body", (net, i, depth, over, way) => rows.push({net, i, depth, over, way})); return rows; };
const AT = net => net.at, xOf = ({net, i}) => [0, 1, 2].reduce((sum, k) => sum + AT(net)[net.from[i * 3 + k] * 3] / 3, 0);

{ // An arm in a sleeve: nothing at rest; moved to one side it comes out there, as far as it does.
  const covers = new Covers(outfit([{wide: .04, skin: true, bone: 1, from: .02, to: .28}, {wide: .045}])); assert.ok(covers.size > 500);
  assert.equal(look(covers, pose()).length, 0); assert.equal(look(covers, pose(null, [.004, 0, 0])).length, 0);
  const rows = look(covers, pose(null, [.012, 0, 0])); assert.ok(rows.length > 50); near(Math.max(...rows.map(row => row.depth)), .007, 6e-4); assert.ok(rows.every(row => xOf(row) > .03)); // Only on the side to which it went.
  assert.equal(look(covers, pose([0, .2, 0])).filter(row => AT(row.net)[row.net.from[row.i * 3] * 3 + 1] < .19).length, 0); } // A sleeve that slid up leaves the arm bare; it is not pierced.

{ // What is out of the sleeve but still under the coat does not show, and the layers of a skirt are left alone.
  const under = {wide: .04, skin: true, bone: 1, from: .02, to: .28}; assert.equal(look(new Covers(outfit([under, {wide: .045}, {wide: .06}])), pose(null, [.012, 0, 0])).length, 0);
  assert.ok(look(new Covers(outfit([under, {wide: .045}, {wide: .06}])), pose(null, [.03, 0, 0])).length > 0);
  assert.equal(look(new Covers(outfit([{wide: .04, bone: 2, from: .02, to: .28}, {wide: .045}])), pose(null, null, [.012, 0, 0])).length, 0); }

{ // An arm that is beside the empty sleeve is not pierced, and neither is one that went into a cloth that was far off at rest.
  const arm = {wide: .04, skin: true, bone: 1, from: .02, to: .28}; assert.equal(look(new Covers(outfit([arm, {wide: .045}])), pose(null, [.1, 0, 0])).filter(row => xOf(row) < .1).length, 0);
  assert.equal(look(new Covers(outfit([{...arm, wide: .03}, {wide: .035}, {wide: .074}])), pose(null, [.012, 0, 0])).length, 0); assert.ok(look(new Covers(outfit([{...arm, wide: .03}, {wide: .035}])), pose(null, [.012, 0, 0])).length > 0);
  assert.equal(look(new Covers(outfit([arm, {wide: .045, inside: true}])), pose()).length, 0); }

{ // More room: the sleeve moves out where it is asked to and nowhere else, the arm not at all, and a seam with another piece holds.
  const model = outfit([{wide: .04, skin: true, bone: 1, from: .02, to: .28}, {wide: .045}]), [mesh] = model.meshes, before = mesh.positions.slice(), point = ROUND * HIGH + 6 * ROUND; near(before[point * 3], .045, 1e-6);
  widen(model, [{mesh: 0, pieces: [ROUND * HIGH], at: [point, 50]}]); near(mesh.positions[point * 3], .05, 2e-5); assert.deepEqual(mesh.positions.subarray(0, point * 3 - 6 * ROUND * 3), before.subarray(0, point * 3 - 6 * ROUND * 3)); const far = point + ROUND / 2; near(mesh.positions[far * 3], before[far * 3], 1e-7);
  const lining = outfit([{wide: .04, inside: true}]); widen(lining, [{mesh: 0, pieces: [0], at: [6 * ROUND, -50]}]); near(lining.meshes[0].positions[6 * ROUND * 3], .045, 2e-5); // The inside of a sleeve faces the arm and still goes outward.
  const sewn = outfit([{wide: .045, to: .15}, {wide: .045, from: .15, to: .3}, {wide: .045, from: .3, to: .4, skin: true}]), cloth = sewn.meshes[0], old = cloth.positions.slice(), ring = n => (n * HIGH + (n ? 0 : HIGH - 1)) * ROUND * 3; // Two cloths and the skin, sewn together.
  widen(sewn, [{mesh: 0, pieces: [0, ROUND * HIGH * 2], at: [(HIGH - 3) * ROUND, 50, ROUND * HIGH * 2 + 3 * ROUND, 50]}]); assert.ok(cloth.positions[(HIGH - 4) * ROUND * 3] > .047); for (const n of [0, 1]) near(cloth.positions[ring(n)], .045, 1e-6); assert.deepEqual(cloth.positions.subarray(ROUND * HIGH * 3), old.subarray(ROUND * HIGH * 3));
  const strange = outfit([{wide: .04}]), same = strange.meshes[0].positions.slice(); widen(strange, [{mesh: 3, pieces: [0], at: [1, 50]}, {mesh: 0, pieces: [99999], at: [1, 50]}, {mesh: 0, pieces: [0], at: [99999, 50]}, {mesh: 0, pieces: [0], at: []}]); widen(strange, undefined); assert.deepEqual(strange.meshes[0].positions, same); }

{ // The whole repair: as much room as the worst moment needs, and the model itself stays as it was until the room is given.
  const model = outfit([{wide: .04, skin: true, bone: 1, from: .02, to: .28}, {wide: .045}]), covers = new Covers(model), actor = pose(null, [.012, 0, 0]), rows = look(covers, actor), before = model.meshes[0].positions.slice();
  const frames = new Map([["a@4", {used: 1, held: covers.meshes.map(net => ({matrices: actor.matrices(), now: net.now.slice()}))}]]); rows.forEach(row => Object.assign(row, {dance: "a", time: 1, frame: "a@4", dances: new Set(["a"])}));
  const made = await room(model, {rows, frames, covers}); assert.ok(made.length > 0); assert.deepEqual(model.meshes[0].positions, before); assert.ok(JSON.stringify(made).length < 6000);
  widen(model, JSON.parse(JSON.stringify(made))); assert.equal(look(covers, actor).length, 0); assert.equal(look(covers, pose()).length, 0);
  const grown = Math.max(...Array.from({length: ROUND * HIGH}, (_, i) => { const at = (ROUND * HIGH + i) * 3; return Math.hypot(model.meshes[0].positions[at], model.meshes[0].positions[at + 2]); })); assert.ok(grown < .045 + .0115, grown);
  // By where it is, what is shown, and from where.
  const [place] = gather(rows); assert.deepEqual([place.skin, place.kind, place.bone, place.dance, place.rows.length], [true, null, "LeftForeArm", "a", rows.length]); const [marks] = marksOf(model, place); assert.ok(marks.out.length > 40 && marks.over.length > 10 && marks.out.every(t => !marks.over.includes(t)));
  const seen = sight(place.most, actor, "body"); near(seen.at[0], .052, 2e-3); near(Math.abs(Math.sin(seen.yaw)), 1, .15);
  // What the outfit had before the edit is told apart, also when it is a little deeper now.
  assert.deepEqual(newer(rows, rows).fresh, []); assert.equal(newer(rows, []).fresh.length, rows.length); assert.equal(newer(rows.map(row => ({...row, depth: row.depth + .005})), rows).old.length, 0); }

{ // Too far out for more room: nothing is offered.
  const model = outfit([{wide: .04, skin: true, bone: 1, from: .02, to: .28}, {wide: .045}]), covers = new Covers(model), actor = pose(null, [.03, 0, 0]), rows = look(covers, actor).filter(row => row.depth > DEEP); assert.ok(rows.length > 5); rows.forEach(row => { row.frame = "a"; });
  assert.deepEqual(await room(model, {rows, frames: new Map([["a", {held: covers.meshes.map(net => ({matrices: actor.matrices(), now: net.now.slice()}))}]]), covers}), []); }
console.log("ok");
