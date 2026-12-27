// SPDX-License-Identifier: AGPL-3.0-or-later
// A part of one made-up outfit on another; tests/test_mod_editor.py runs it.
import assert from "node:assert/strict";
import {standing} from "../mod-editor/body.js";
import {Bundle} from "../mod-editor/bundle.js";
import {goneIn, toText, withoutParts} from "../mod-editor/cut.js";
import {graft, mainOf, nextNumber, numberOf, prepare, preview} from "../mod-editor/graft.js";
import {Model, shape} from "../mod-editor/model.js";
import {Actor} from "../mod-editor/motion.js";
import {build, neededFiles} from "../mod-editor/worker.js";
import {outfit} from "./made_up_outfit.mjs";

const near = (a, b, by = 1e-5) => assert.ok(Math.abs(a - b) < by, `${a} is not ${b}`), open = raw => { const model = new Model(new Bundle(raw)); model.reset(); return model; }, faces = (model, test) => toText(Uint8Array.from(mainOf(model).bones, id => test.test(model.bones.get(id).name) ? 1 : 0));
const plain = outfit({strands: ["LeftFrontSkirt"], ball: .2}), other = outfit({name: "mdl_chr_bb-idol-00_body", ball: .07, shade: 3}), bows = faces(open(other), /BackBow/), spots = model => standing(model, mainOf(model)).points, one = {raw: other, faces: bows, number: 1};
const put = (raw, ...parts) => { const bundle = new Bundle(raw), told = parts.map(part => graft(bundle, part)); return {model: open(bundle.save()), told}; };

// The file that is written holds everything of both: the points where they stood, bones, components, a material with its picture, and the table.
{ const {model, told: [told]} = put(plain, one), mesh = mainOf(model), before = spots(open(plain)), from = spots(open(other)), now = spots(model); assert.deepEqual(told, {triangles: 4, points: 12, bones: 6, swinging: 6, chains: 1});
  before.forEach((v, i) => near(now[i], v)); const start = before.length; for (let i = 0; i < 36; i++) near(now[start + i], from[2 * 9 + i]); // The bows follow Hips and Head in the other file.
  assert.deepEqual(mesh.materials.map(numberOf), [0, 1]); assert.equal(mesh.parts[1].length, 12); assert.equal(mesh.materials[1].slots._BaseMap.name, "g1_t_chr_bb-idol-00_bdy_col"); assert.notDeepEqual(mesh.materials[1].slots._BaseMap.raw, mesh.materials[0].slots._BaseMap.raw);
  const strands = model.strands().filter(row => /_g1$/.test(row.name)); assert.deepEqual(strands.map(row => [row.kind, row.rows.length]), [["ribbon", 3], ["ribbon", 3]]); assert.equal(model.bones.get(model.byName.get("LeftBackBow1_S_g1").parent).name, "Hips"); assert.equal(model.bones.get(model.byName.get("LeftBackBow3_S_End_g1").parent).name, "LeftBackBow2_S_g1");
  const {assets} = model, table = assets.read(assets.objects.find(row => row.type === "AssetBundle")); assert.equal(table.m_PreloadTable.length, assets.objects.length - 1); assert.equal(table.m_Container[0].second.preloadSize, table.m_PreloadTable.length); assert.equal(table.after, 77);
  const known = new Set(assets.objects.map(row => row.id)), look = value => { if (value && typeof value === "object" && !ArrayBuffer.isView(value)) { if ("m_PathID" in value) { if (!value.m_FileID && value.m_PathID) assert.ok(known.has(value.m_PathID), String(value.m_PathID)); } else Object.values(value).forEach(look); } }; for (const object of assets.objects) look(assets.read(object)); // No link leads nowhere.
  const kids = model.byName.get("Hips").node.m_Children.map(link => model.bones.get(link.m_PathID).name); assert.deepEqual(kids.sort(), ["Head", "LeftBackBow1_S_g1", "LeftFrontSkirt1_S", "RightBackBow1_S_g1"]);
  const value = assets.read(assets.byId.get(mesh.renderer.m_Mesh.m_PathID)); assert.equal(value.m_BoneNameHashes.length, mesh.bones.length); assert.equal(value.m_BonesAABB.length, mesh.bones.length); assert.equal(new Set(value.m_BoneNameHashes).size, mesh.bones.length); }

// Its cloth keeps off the bodies of its own outfit, and that of this outfit off its own; so both swing as before.
{ const {model} = put(plain, one), masks = kind => model.scripts.filter(row => row.kind === kind).map(row => [row.bone, (row.value.dynamicCollider ?? row.value.staticCollider).collisionMask, (row.value.dynamicCollider ?? row.value.staticCollider).float_A]); const bodies = masks("ActorSwingStaticBone"), cloth = masks("ActorSwingDynamicBone"); assert.equal(bodies.length, 2);
  for (const [bone, mask] of cloth) for (const [, body, size] of bodies) assert.equal((mask & body) !== 0, Math.abs(size - (/_g1$/.test(bone) ? .07 : .2)) < 1e-6, bone);
  const swing = (raw, mark) => { const actor = new Actor([["body", raw]]), rows = actor.sway.rows.filter(row => row.node.name.endsWith(mark) && /Bow|Skirt/.test(row.node.name)); actor.still(); for (let i = 0; i < 33; i++) { actor.nodes[1].p = [Math.sin(i / 5) * .1, 1, 0]; actor.finish(1); } return new Map(rows.map(row => [row.node.name, row.node.q])); };
  const alone = swing(open(other), ""), mine = swing(open(plain), ""), both = swing(model, ""); assert.deepEqual([alone.size, mine.size, both.size], [6, 3, 9]); for (const [name, q] of alone) q.forEach((v, k) => near(both.get(name + "_g1")[k], v, 1e-6)); for (const [name, q] of mine) q.forEach((v, k) => near(both.get(name)[k], v, 1e-6)); assert.ok([...alone.values()].some(q => q[3] < .999)); }

// A file without swinging parts gets the kinds of components that it lacks, also with their descriptions in another file.
{ const {model, told: [told]} = put(outfit({strands: [], swings: false, chain: false}), one); assert.deepEqual([told.swinging, told.chains], [6, 1]); assert.equal(model.strands().length, 2); }

// A place: moved, larger and turned, in the file and in the picture alike. The size goes into the lengths of the bones.
{ const place = {x: .1, y: -.05, size: .5, turn: 90}, {model} = put(plain, {...one, place}), shown = put(plain, one).model; preview(shown, 1, prepare(open(plain), open(other), {faces: bows}), place); const a = spots(model), b = spots(shown), c = spots(put(plain, one).model); a.forEach((v, i) => near(b[i], v, 1e-6)); assert.ok(c.some((v, i) => Math.abs(v - a[i]) > .05));
  near(Math.hypot(...["x", "y", "z"].map(k => model.byName.get("LeftBackBow2_S_g1").p[k])), .15); for (const k of ["x", "y", "z"]) near(model.byName.get("LeftBackBow1_S_g1").s[k], 1); preview(shown, 1, prepare(open(plain), open(other), {faces: bows}), {}); spots(shown).forEach((v, i) => near(v, c[i], 1e-6));
  assert.deepEqual(put(plain, {...one, place: {x: 99, size: -99, turn: "?"}}).model.meshes[0].count, model.meshes[0].count); } // Senseless numbers are held within their limits.

// The light goes with a part: where the body of the wearer bends it, and where it is moved about after the measures were changed.
{ const [mesh] = open(other).meshes, bent = {moves: mesh.positions.map((v, i) => i % 3 === 2 ? mesh.positions[i - 1] * .6 : 0), hangs: []}, facing = body => prepare(open(plain), open(other), {faces: bows, body}), [flat, lean] = [facing(), facing(bent)]; assert.ok(flat.used.some(v => Math.hypot(...[0, 1, 2].map(r => flat.other.normals[v * 3 + r] - lean.other.normals[v * 3 + r])) > .1));
  const place = {turn: 60, tilt: 30}, edit = {kind: "body", asset: "aa-idol-00", measure: {waist: .5}, sway: {ribbon: {thick: .8, length: .5}}}, saved = put(plain, {...one, place}).model, shown = put(plain, one).model; shape(saved, edit); shape(shown, edit); preview(shown, 1, prepare(open(plain), open(other), {faces: bows}), place); shape(shown, edit);
  assert.notEqual(mainOf(saved).normals, mainOf(saved).facing[0]); mainOf(saved).normals.forEach((v, i) => near(mainOf(shown).normals[i], v, 1e-4)); }
// The game finds objects by halving the list: new ones stand among the old ones by their ids, and each still leads to its own bytes.
{ const {assets: [before]} = new Bundle(plain.slice()), own = before.objects.map(row => row.id).sort((a, b) => a < b ? -1 : 1), last = before.objects.at(-1), bundle = new Bundle(plain.slice()), [assets] = bundle.assets, raw = before.bytes.slice(last.start, last.start + last.size), low = own[0] - 1n, high = own.at(-1) + 1n;
  const file = new assets.constructor(assets.add([{id: high, type: 0, raw}, {id: low, type: 0, raw: Uint8Array.from([1, 2, 3, 4])}])), ids = file.objects.map(row => row.id); assert.deepEqual(ids, [low, ...own, high]); assert.deepEqual([...file.bytes.subarray(file.objects[0].start, file.objects[0].start + 4)], [1, 2, 3, 4]);
  for (const row of before.objects) { const now = file.byId.get(row.id); assert.deepEqual(file.bytes.slice(now.start, now.start + now.size), before.bytes.slice(row.start, row.start + row.size)); }
  const all = new Bundle(put(plain, one).model.bundle.save()).assets[0].objects.map(row => row.id); all.forEach((id, i) => assert.ok(!i || id > all[i - 1])); assert.ok(all.length > before.objects.length); }
// A finished file that is opened as a model of its own knows no recipe, but its parts keep their numbers: the next one gets another.
{ assert.equal(nextNumber(open(plain), []), 1); assert.equal(nextNumber(open(plain), [{id: 4}]), 5); const baked = put(plain, one).model.bundle.save(), number = nextNumber(open(baked), []); assert.equal(number, 2); const twice = put(baked, {...one, number}).model, names = [...twice.bones.values()].map(bone => bone.name); assert.equal(new Set(names).size, names.length);
  const moved = put(baked, {...one, number}).model, before = spots(moved); preview(moved, number, prepare(open(baked), open(other), {faces: bows}), {x: .2}); const after = spots(moved), first = open(baked).meshes[0].count; for (let i = 0; i < after.length; i++) near(after[i] - before[i], i >= first * 3 && i % 3 === 0 ? .2 : 0, 1e-5); }
// On a taller person the part goes up with the body and grows with it.
{ const tall = open(put(outfit({strands: [], tall: 1.2}), one).model.bundle.save()), at = tall.world().get(tall.byName.get("LeftBackBow1_S_g1").id); near(at[13], 1.2); near(at[14], -.12); }

// Two parts, edits on top, and the whole way through a recipe; cut triangles stay the right ones when a part is taken off.
{ const recipe = {v: 1, kind: "body", asset: "aa-idol-00", colors: [], grafts: [{id: 2, asset: "bb-idol-00", faces: bows, place: {}}, {id: 5, asset: "bb-idol-00", faces: bows, place: {y: .2}}], sway: {"ribbon/LeftBackBow1_S_g5": {length: 1}}, cut: {0: toText(Uint8Array.from([0, 0, 1, 0, 1, 0, 0, 0, 0, 1, 0, 0]))}};
  assert.deepEqual(neededFiles(recipe).graft5, "mdl_chr_bb-idol-00_body"); const [[file, raw]] = build({recipe, files: {original: plain, graft2: other, graft5: other}, images: {}, platform: "android"}), model = open(raw), mesh = mainOf(model); assert.equal(file, "mdl_chr_aa-idol-00_body"); assert.deepEqual(mesh.materials.map(numberOf), [0, 2, 5]);
  assert.deepEqual(mesh.parts.map(part => Array.from({length: part.length / 3}, (_, t) => part[t * 3] === part[t * 3 + 1])), [[false, false, true, false], [true, false, false, false], [false, true, false, false]]); near(model.byName.get("LeftBackBow2_S_g5").p.y, -.2, 1e-4); near(model.byName.get("LeftBackBow2_S_g2").p.y, -.1, 1e-4);
  const text = withoutParts(recipe.cut[0], mesh, i => numberOf(mesh.materials[i]) === 2), fewer = put(plain, {...one, number: 5}).model; assert.deepEqual([...goneIn({cut: {0: text}}, fewer, 0)], [0, 0, 1, 0, 0, 1, 0, 0]); assert.equal(withoutParts(toText(new Uint8Array(12)), mesh, () => false), null);
  assert.throws(() => build({recipe, files: {original: plain}, images: {}, platform: "android"}), /mod_original_missing/); assert.throws(() => put(plain, {...one, faces: ""}), /graft_empty/); shape(model, {kind: "body", asset: "aa-idol-00"}); }
console.log("parts hold");
