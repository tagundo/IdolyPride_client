// SPDX-License-Identifier: AGPL-3.0-or-later
// Ornaments that a thicker body would swallow, on a made-up arm with a sleeve and a button; tests/test_mod_editor.py runs it.
import assert from "node:assert/strict";
import {reseat, seats} from "../mod-editor/seat.js";

const ROUND = 32, HIGH = 21, ONE = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], near = (a, b, by = 1e-6) => assert.ok(Math.abs(a - b) <= by, `${a} is not ${b}`);
/** ``tubes``: {wide, skin, bone}; ``plates``: {x, y, z, side, bone, area}: small squares that look along x, each of nine points. Each is a piece of its own. */
function outfit(tubes, plates, names = ["LeftArm", "LeftBackBow1_S", "LeftFrontSkirt1_S"]) {
  const positions = [], joints = [], weights = [], list = [], triangles = [], pieces = [], of = [], point = (x, y, z, bone) => { positions.push(x, y, z); joints.push(bone, 0, 0, 0); weights.push(1, 0, 0, 0); return positions.length / 3 - 1; }, face = row => { list.push(...row); triangles.push({corners: row, area: 1}); of.push(pieces.length); };
  for (const {wide, skin = false, bone = 0} of tubes) { const first = positions.length / 3; for (let y = 0; y < HIGH; y++) for (let a = 0; a < ROUND; a++) point(Math.cos(a / ROUND * 2 * Math.PI) * wide, y * .015, Math.sin(a / ROUND * 2 * Math.PI) * wide, bone);
    for (let y = 0; y + 1 < HIGH; y++) for (let a = 0; a < ROUND; a++) { const p = first + y * ROUND + a, q = first + y * ROUND + (a + 1) % ROUND; face([p, p + ROUND, q]); face([q, p + ROUND, q + ROUND]); } pieces.push({id: first, triangles: [], area: 2 * Math.PI * wide * .3, skin, bone: names[bone], on: null, joined: false}); }
  for (const {x, y = .15, z = 0, side = .006, bone = 0} of plates) { const first = positions.length / 3; for (let i = 0; i < 9; i++) point(x, y + (Math.floor(i / 3) - 1) * side, z + (i % 3 - 1) * side, bone); for (const i of [0, 1, 3, 4]) { const p = first + i; face([p, p + 3, p + 1]); face([p + 1, p + 3, p + 4]); } pieces.push({id: first, triangles: [], area: side * side * 4, skin: false, bone: names[bone], on: null, joined: false}); }
  const bones = new Map(names.map((name, id) => [id, {id, name}])), mesh = {count: positions.length / 3, positions: Float32Array.from(positions), original: Float32Array.from(positions), joints: Uint16Array.from(joints), weights: Float32Array.from(weights), colors: [1], uv: [1], bind: names.map(() => ONE), bones: names.map((_, i) => i), parts: [Uint32Array.from(list)], pieces: {list: pieces, of: Int32Array.from(of), triangles}};
  return {meshes: [mesh], bones, world: () => new Map(names.map((_, i) => [i, ONE]))};
}
const tube = ROUND * HIGH, plate = (mesh, tubes, n = 0) => Array.from({length: 9}, (_, i) => { const at = (tubes * tube + n * 9 + i) * 3; return [...mesh.positions.subarray(at, at + 3)]; });
/** The tubes ``by`` times as thick, the plates as they were. */
const thicker = (model, tubes, by) => { const {positions} = model.meshes[0]; for (let i = 0; i < tubes * tube; i++) { positions[i * 3] *= by; positions[i * 3 + 2] *= by; } };

{ // A button on a sleeve: it comes out as far as it went in, keeps its shape, and the sleeve stays.
  const model = outfit([{wide: .04, skin: true}, {wide: .045}], [{x: .047}]), [mesh] = model.meshes, found = seats(model); assert.equal(found[0].rows.length, 1); thicker(model, 2, 1.4); const cloth = mesh.positions.slice(0, 2 * tube * 3), before = plate(mesh, 2); reseat(model, found); const after = plate(mesh, 2);
  assert.deepEqual(mesh.positions.slice(0, 2 * tube * 3), cloth); for (const [x] of after) assert.ok(x > .063 && x < .068, String(x)); for (let i = 1; i < 9; i++) for (let k = 0; k < 3; k++) near(after[i][k] - after[0][k], before[i][k] - before[0][k], 6e-4); }
{ // What still shows is not touched: a little thicker, thinner, and no change at all.
  for (const by of [1.02, .7, 1]) { const model = outfit([{wide: .04, skin: true}, {wide: .045}], [{x: .047}]), [mesh] = model.meshes, found = seats(model); thicker(model, 2, by); const before = mesh.positions.slice(); reseat(model, found); assert.deepEqual(mesh.positions, before); } }
{ // What was under the sleeve before stays there, and so does what lies on nothing.
  const model = outfit([{wide: .04, skin: true}, {wide: .05}], [{x: .042}, {x: .2}]), [mesh] = model.meshes, found = seats(model); thicker(model, 2, 1.4); const before = mesh.positions.slice(); reseat(model, found); assert.deepEqual(mesh.positions, before); }
{ // A button of the bodice does not ride on a skirt that swings under it; a bow that swings itself does.
  for (const [bone, rides] of [[0, false], [1, true]]) { const model = outfit([{wide: .045, bone: 2}], [{x: .047, bone}]), [mesh] = model.meshes, found = seats(model); assert.equal(!!found[0], rides); if (!rides) continue; thicker(model, 1, 1.4); reseat(model, found); assert.ok(plate(mesh, 1).every(([x]) => x > .063)); } }
{ // Two ornaments, one over the other, go together and stay in their order.
  const model = outfit([{wide: .045}], [{x: .047}, {x: .0485, side: .003}]), [mesh] = model.meshes, found = seats(model); assert.equal(found[0].rows.length, 1); thicker(model, 1, 1.5); reseat(model, found); const low = plate(mesh, 1), high = plate(mesh, 1, 1); assert.ok(low.every(([x]) => x > .067)); assert.ok(Math.min(...high.map(([x]) => x)) > Math.max(...low.map(([x]) => x)) - 1e-4); }
{ const model = outfit([{wide: .045}], []); assert.deepEqual(seats(model), [null]); reseat(model, [null]); } // Nothing to do without ornaments.
