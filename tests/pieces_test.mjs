// SPDX-License-Identifier: AGPL-3.0-or-later
// Taking pieces of an outfit away, and its picture for the lists, on made-up data; tests/test_mod_editor.py runs it.
import assert from "node:assert/strict";
import {ICON, boxOf, clothOnly, sticker} from "../mod-editor/icon.js";
import {dressed, leaveOut, nameOf, piecesOf, together} from "../mod-editor/pieces.js";
import {hiddenIn} from "../mod-editor/worker.js";

// A figure of rings: an inner dress, a skirt around it, an apron over the skirt, a button on the apron, legs of skin and a sock.
const BONES = ["Hips", "Spine", "LeftArm", "LeftUpLeg", "LeftLeg", "LeftFrontSkirt1_S", "Apron_S"], bones = new Map(BONES.map((name, id) => [id, {id, name}])), HEIGHTS = {Hips: 1, Spine: 1.1, LeftArm: 1.35, LeftUpLeg: .95};
const model = {bones, byName: new Map([...bones.values()].map(bone => [bone.name, bone])), world: () => new Map([...bones.values()].map(({id, name}) => [id, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, HEIGHTS[name] ?? .9, 0, 1]]))};
const COLOURS = [[70, 90, 200], [250, 222, 208]], block = rgb => { const raw = new Uint8Array(16); raw.set([0xfc, 0xfd, 255, 255, 255, 255, 255, 255]); rgb.forEach((v, i) => { raw[8 + i * 2] = raw[9 + i * 2] = v; }); raw[14] = raw[15] = 255; return raw; }, texture = {name: "t", width: 8, height: 4, block: 4, levels: [{raw: Uint8Array.from(COLOURS.flatMap(rgb => [...block(rgb)])), width: 8, height: 4}]};
function figure(rows) {
  const out = {count: 0, positions: [], uv: [], colors: [], joints: [], weights: [], parts: [[]], bones: BONES.map((_, i) => i), materials: [{slots: {_BaseMap: texture}}]};
  for (const {radius, low, high, line, bone, skin = false, from = 0, to = 24, x = 0} of rows) for (let k = from; k < to; k++) { const at = out.count, [a, b] = [k, k + 1].map(v => v / 24 * Math.PI * 2); for (const [turn, y] of [[a, low], [b, low], [b, high], [a, high]]) { out.positions.push(x + Math.sin(turn) * radius, y, Math.cos(turn) * radius); out.uv.push(skin ? .75 : .25, .5); out.colors.push(line / 255, 0, 0, 1); out.joints.push(BONES.indexOf(bone), 0, 0, 0); out.weights.push(1, 0, 0, 0); out.count++; } out.parts[0].push(at, at + 1, at + 2, at, at + 2, at + 3); }
  for (const key of ["positions", "uv", "colors", "joints", "weights"]) out[key] = Float32Array.from(out[key]); out.parts = [Uint32Array.from(out.parts[0])]; return out;
}
const DRESS = {radius: .1, low: .78, high: 1.34, line: 10, bone: "Spine"}, SKIRT = {radius: .16, low: .7, high: 1.05, line: 20, bone: "LeftFrontSkirt1_S"}, APRON = {radius: .18, low: .8, high: 1, line: 30, bone: "Apron_S", from: 20, to: 24}, BUTTON = {radius: .183, low: .89, high: .9, line: 40, bone: "Apron_S", from: 22, to: 23}, LEG = {radius: .06, low: .3, high: .78, line: 50, bone: "LeftUpLeg", skin: true}, SOCK = {radius: .063, low: .1, high: .3, line: 60, bone: "LeftLeg"};
{ const mesh = figure([DRESS, SKIRT, APRON, BUTTON, LEG, SOCK]), pieces = piecesOf(model, mesh), {list} = pieces, find = line => list.findIndex(piece => Math.round(mesh.colors[piece.id * 4] * 255) === line); assert.equal(list.length, 6); assert.equal(pieces.of.length, mesh.parts[0].length / 3);
  const [dress, skirt, apron, button, leg, sock] = [10, 20, 30, 40, 50, 60].map(find); assert.deepEqual([list[leg].skin, list[dress].skin, list[button].on, list[apron].on], [true, false, apron, null]); assert.deepEqual(together(pieces, apron).sort(), [apron, button].sort()); assert.deepEqual(together(pieces, button), [button]); assert.deepEqual([nameOf(list[skirt]), nameOf(list[sock]), nameOf(list[dress])], ["skirt", "leg", "chest"]);
  // An apron over a skirt may go, a sock, and a skirt over a whole dress; the last cloth of the trunk stays, also where something else hides it.
  assert.deepEqual([[apron, button], [button], [sock], [skirt], [dress], [skirt, dress]].map(gone => dressed(model, mesh, gone)), [true, true, true, true, false, false]);
  const before = mesh.parts[0].slice(), ids = [list[apron].id, list[button].id]; assert.deepEqual(leaveOut(model, mesh, [...ids, 123456]).sort(), [...ids].sort()); const now = mesh.parts[0]; assert.equal(now.length, before.length); for (let t = 0; t < now.length / 3; t++) assert.equal(now[t * 3] === now[t * 3 + 1] && now[t * 3 + 1] === now[t * 3 + 2], [apron, button].includes(pieces.of[t])); leaveOut(model, mesh, []); assert.deepEqual([...mesh.parts[0]], [...before]);
  // Opened again, the same pieces have the same names.
  assert.deepEqual(piecesOf(model, figure([DRESS, SKIRT, APRON, BUTTON, LEG, SOCK])).list.map(piece => piece.id), list.map(piece => piece.id)); assert.deepEqual(hiddenIn({hidden: ["0:5", "1:7", "0:9"]}, 0), [5, 9]); assert.deepEqual(hiddenIn({}, 0), []);
  // The picture shows the cloth without skin and socks.
  const only = clothOnly(model, mesh)[0]; for (let t = 0; t < only.length / 3; t++) assert.equal(only[t * 3] !== only[t * 3 + 1], ![leg, sock].includes(pieces.of[t])); }
// A skirt stays when only something that nobody saw is below it, or nothing at all.
for (const rows of [[{...DRESS, low: 1.04}, {...DRESS, high: 1, line: 11}, SKIRT], [{...DRESS, low: 1.04}, SKIRT], [{...DRESS, skin: true}, SKIRT]]) { const mesh = figure(rows), {list} = piecesOf(model, mesh); assert.equal(dressed(model, mesh, [list.findIndex(piece => Math.round(mesh.colors[piece.id * 4] * 255) === 20)]), false); }
{ const mesh = figure([DRESS]); mesh.colors = null; assert.equal(piecesOf(model, mesh).list.length, 0); assert.deepEqual(leaveOut(model, mesh, [1]), []); assert.deepEqual(clothOnly(model, mesh), mesh.parts); }

// The sticker: the drawing in the middle, a dark edge around it, nothing beside it.
{ const edge = ICON * 4, large = new Uint8Array(edge * edge * 4); for (let y = 400; y < 640; y++) for (let x = 300; x < 700; x++) large.set([200, 40, 60, 255], (y * edge + x) * 4); assert.deepEqual(boxOf(large, edge), [300, 400, 700, 640]); assert.equal(boxOf(new Uint8Array(64), 4), null);
  const out = sticker(large, edge), at = (x, y) => [...out.subarray((y * ICON + x) * 4, (y * ICON + x) * 4 + 4)]; assert.deepEqual(at(125, 130), [200, 40, 60, 255]); assert.deepEqual(at(125, 97), [38, 34, 44, 255]); assert.equal(at(125, 90)[3], 0); assert.equal(at(0, 0)[3], 0); }
console.log("pieces and pictures hold");
