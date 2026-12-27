// SPDX-License-Identifier: AGPL-3.0-or-later
// Taking pieces of an outfit away, and its picture for the lists, on made-up data; tests/test_mod_editor.py runs it.
import assert from "node:assert/strict";
import {ICON, boxOf, clothOnly, sticker} from "../mod-editor/icon.js";
import {apply, area, covers, fromText, goneIn, island, mirrored, piece, screenOf, sizeOf, toText, under, wider} from "../mod-editor/cut.js";
import {piecesOf, together} from "../mod-editor/pieces.js";

// A figure of rings: an inner dress, a skirt around it, an apron over the skirt, a button on the apron, legs of skin and a sock.
const BONES = ["Hips", "Spine", "LeftArm", "LeftUpLeg", "LeftLeg", "LeftFrontSkirt1_S", "Apron_S"], bones = new Map(BONES.map((name, id) => [id, {id, name}])), HEIGHTS = {Hips: 1, Spine: 1.1, LeftArm: 1.35, LeftUpLeg: .95};
const model = {bones, byName: new Map([...bones.values()].map(bone => [bone.name, bone])), world: () => new Map([...bones.values()].map(({id, name}) => [id, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, HEIGHTS[name] ?? .9, 0, 1]]))};
const COLOURS = [[70, 90, 200], [250, 222, 208]], block = rgb => { const raw = new Uint8Array(16); raw.set([0xfc, 0xfd, 255, 255, 255, 255, 255, 255]); rgb.forEach((v, i) => { raw[8 + i * 2] = raw[9 + i * 2] = v; }); raw[14] = raw[15] = 255; return raw; }, texture = {name: "t", width: 8, height: 4, block: 4, levels: [{raw: Uint8Array.from(COLOURS.flatMap(rgb => [...block(rgb)])), width: 8, height: 4}]};
function figure(rows) {
  const out = {count: 0, positions: [], uv: [], colors: [], joints: [], weights: [], parts: [[]], bones: BONES.map((_, i) => i), materials: [{slots: {_BaseMap: texture}}]};
  for (const {radius, low, high, line, bone, skin = false, from = 0, to = 24, x = 0} of rows) for (let k = from; k < to; k++) { const at = out.count, [a, b] = [k, k + 1].map(v => v / 24 * Math.PI * 2); for (const [turn, y] of [[a, low], [b, low], [b, high], [a, high]]) { out.positions.push(x + Math.sin(turn) * radius, y, Math.cos(turn) * radius); out.uv.push(skin ? .75 : .25, .5); out.colors.push(...skin ? [.49, .078, .02] : [line / 255, 0, 0], 1); out.joints.push(BONES.indexOf(bone), 0, 0, 0); out.weights.push(1, 0, 0, 0); out.count++; } out.parts[0].push(at, at + 1, at + 2, at, at + 2, at + 3); }
  for (const key of ["positions", "uv", "colors", "joints", "weights"]) out[key] = Float32Array.from(out[key]); out.parts = [Uint32Array.from(out.parts[0])]; return out;
}
const DRESS = {radius: .1, low: .78, high: 1.34, line: 10, bone: "Spine"}, SKIRT = {radius: .16, low: .7, high: 1.05, line: 20, bone: "LeftFrontSkirt1_S"}, APRON = {radius: .18, low: .8, high: 1, line: 30, bone: "Apron_S", from: 20, to: 24}, BUTTON = {radius: .183, low: .89, high: .9, line: 40, bone: "Apron_S", from: 22, to: 23}, LEG = {radius: .06, low: .3, high: .78, line: 50, bone: "LeftUpLeg", skin: true}, SOCK = {radius: .063, low: .1, high: .3, line: 60, bone: "LeftLeg"};
const colour = (mesh, piece) => Math.round(mesh.colors[piece.id * 4] * 255), all = [DRESS, SKIRT, APRON, BUTTON, LEG, SOCK], numbers = set => [...set].flatMap((on, i) => on ? [i] : []), setOf = (size, list) => { const set = new Uint8Array(size); for (const t of list) set[t] = 1; return set; };
{ const mesh = figure(all), pieces = piecesOf(model, mesh), {list, of} = pieces, find = line => list.findIndex(row => colour(mesh, row) === line); assert.equal(list.length, 6); const [dress, , apron, button, , sock] = [10, 20, 30, 40, 50, 60].map(find), leg = list.findIndex(row => row.skin), size = sizeOf(mesh); assert.equal(of.length, size);
  assert.deepEqual([list[button].on, list[apron].on, list[dress].skin], [apron, null, false]); assert.deepEqual(together(pieces, apron).sort(), [apron, button].sort()); assert.deepEqual(together(pieces, button), [button]);
  // A tap on the apron chooses the apron with its button; "all connected" stops where nothing touches.
  const first = of.indexOf(apron), taken = piece(model, mesh, first); assert.ok(taken.every(t => [apron, button].includes(of[t])) && taken.length === of.filter(place => [apron, button].includes(place)).length); assert.ok(island(mesh, first).every(t => of[t] === apron)); assert.equal(island(mesh, first, t => t === first).length, 1);
  // Cut triangles lose their size and come back; the recipe keeps them as text, or as pieces from the first version.
  const before = mesh.parts[0].slice(), set = setOf(size, taken); assert.deepEqual([...fromText(toText(set), size)], [...set]); assert.deepEqual([...fromText("no text!", 9)], Array(9).fill(0)); assert.equal(apply(mesh, set), taken.length); for (let t = 0; t < size; t++) assert.equal(mesh.parts[0][t * 3] === mesh.parts[0][t * 3 + 1], !!set[t]); assert.equal(sizeOf(mesh), size);
  const outfit = {...model, meshes: [mesh]}; assert.deepEqual([...goneIn({cut: {0: toText(set)}}, outfit, 0)], [...set]); assert.deepEqual([...goneIn({hidden: [`0:${list[apron].id}`, `0:${list[button].id}`, "1:3"]}, outfit, 0)], [...set]); assert.equal(numbers(goneIn({}, outfit, 0)).length, 0); apply(mesh, new Uint8Array(size)); assert.deepEqual([...mesh.parts[0]], [...before]);
  assert.deepEqual(piecesOf(model, figure(all)).list.map(row => row.id), list.map(row => row.id)); // Opened again, the same.
  // One ring more and one less, and the other side.
  const one = setOf(size, [of.indexOf(dress) + 20]), more = wider(mesh, one, true); assert.ok(numbers(more).length > 4); assert.ok(numbers(wider(mesh, more, false)).includes(numbers(one)[0])); assert.equal(numbers(wider(mesh, one, false)).length, 0);
  const pair = {count: 6, positions: Float32Array.from([.1, 1, 0, .12, 1, 0, .1, 1.02, 0, -.1, 1, 0, -.12, 1, .001, -.1, 1.02, 0]), parts: [Uint32Array.from([0, 1, 2, 3, 5, 4])]}; assert.deepEqual(mirrored(pair, [0]), [1]); assert.deepEqual(mirrored(pair, [1]), [0]); assert.deepEqual(mirrored({...pair, form: undefined, sides: undefined, positions: pair.positions.map((v, i) => i > 8 && i % 3 === 1 ? v + .1 : v)}, [0]), []);
  // The picture shows the cloth without skin and socks.
  const only = clothOnly(model, mesh)[0]; for (let t = 0; t < size; t++) assert.equal(only[t * 3] !== only[t * 3 + 1], ![leg, sock].includes(of[t])); }
{ const mesh = figure([DRESS]); mesh.colors = null; assert.equal(piecesOf(model, mesh).list.length, 0); assert.deepEqual(piece(model, mesh, 5), [5]); assert.deepEqual(covers(model, mesh, new Uint8Array(sizeOf(mesh)).fill(1)), []); assert.deepEqual(clothOnly(model, mesh), mesh.parts); }

// Whatever leaves a hole or other cloth may go. A piece that alone covers the skin of the chest or the hips stays, and stays whole: no scraps.
{ const line = 20, gone = rows => { const mesh = figure(rows), {list, of} = piecesOf(model, mesh), place = list.findIndex(row => colour(mesh, row) === line); return {kept: covers(model, mesh, setOf(of.length, [...of].flatMap((p, t) => p === place ? [t] : []))), of, place}; };
  for (const rows of [[SKIRT], [DRESS, SKIRT], [{...SKIRT, low: .3, high: .7}, {...LEG, low: .2, high: .75}]]) assert.equal(gone(rows).kept.length, 0); const {kept, of, place} = gone([{...DRESS, skin: true, high: 1.04}, SKIRT]); assert.deepEqual(kept, [...of].flatMap((p, t) => p === place ? [t] : [])); assert.equal(gone([{...DRESS, skin: true, high: 1.04}, {...DRESS, radius: .11, high: 1.05, line: 11}, SKIRT]).kept.length, 0);
  // Two layers at once: the inner one stays, the outer one goes. A ribbon on a garment deleted earlier goes, too: the garment comes back whole.
  const mesh = figure([{...DRESS, skin: true, high: 1.04}, {...DRESS, radius: .11, high: 1.05, line: 11}, SKIRT]), pieces = piecesOf(model, mesh), at = line => pieces.list.findIndex(row => colour(mesh, row) === line), set = (...lines) => setOf(pieces.of.length, [...pieces.of].flatMap((p, t) => lines.some(line => p === at(line)) ? [t] : [])), inner = [...pieces.of].flatMap((p, t) => p === at(11) ? [t] : []);
  assert.deepEqual(covers(model, mesh, set(11, 20)), inner); assert.deepEqual(covers(model, mesh, set(11)), []); assert.deepEqual(covers(model, mesh, set(20)), []);
  // Scraps that an older version left of a piece: chosen and deleted once more, the piece is whole again.
  const most = set(11, 20); for (const t of inner.slice(0, 5)) most[t] = 0; assert.deepEqual(covers(model, mesh, most), inner); }


// Two squares seen from the front, one behind the other, and one that shows its back.
{ const square = (z, size, turned) => ({points: Float32Array.from([-size, -size, z, size, -size, z, size, size, z, -size, size, z]), index: Uint32Array.from(turned ? [0, 1, 2, 0, 2, 3] : [0, 2, 1, 0, 3, 2])}), matrix = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, -.1, .2, 0, 0, 0, 1], rows = [square(-1, .3), square(1, .6), square(-2, .2, true)], screen = screenOf(rows, matrix, 100, 100);
  const seenAt = (x, y, reach) => under(screen, x, y, reach)?.row; assert.equal(seenAt(1, 1), undefined); const near = screen.ids[50 * 100 + 50]; assert.ok(near >= 0 && near < 4); assert.equal(under(screen, 1, 50, 3), null); const edge = [...screen.ids.subarray(5000, 5100)].findIndex(id => id >= 0); assert.ok(edge > 3); assert.equal(under(screen, edge - 4, 50, 2), null); assert.ok(under(screen, edge - 4, 50, 8));
  const front = near >> 1, behind = 1 - front, whole = [0, 0, 100, 100]; assert.equal(area(screen, front, whole, () => true, false).length, 2); assert.equal(area(screen, behind, [48, 48, 52, 52], () => true, false).length, 0); assert.equal(area(screen, behind, whole, () => true, true).length, 2); assert.equal(area(screen, 2, whole, () => true, false).length, 0); assert.equal(area(screen, 2, whole, () => true, true).length, 2); }

// The sticker: the drawing in the middle, a dark edge around it, nothing beside it.
{ const edge = ICON * 4, large = new Uint8Array(edge * edge * 4); for (let y = 400; y < 640; y++) for (let x = 300; x < 700; x++) large.set([200, 40, 60, 255], (y * edge + x) * 4); assert.deepEqual(boxOf(large, edge), [300, 400, 700, 640]); assert.equal(boxOf(new Uint8Array(64), 4), null);
  const out = sticker(large, edge), at = (x, y) => [...out.subarray((y * ICON + x) * 4, (y * ICON + x) * 4 + 4)]; assert.deepEqual(at(125, 130), [200, 40, 60, 255]); assert.deepEqual(at(125, 97), [38, 34, 44, 255]); assert.equal(at(125, 90)[3], 0); assert.equal(at(0, 0)[3], 0); }
console.log("pieces and pictures hold");
