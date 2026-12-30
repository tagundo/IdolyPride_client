// SPDX-License-Identifier: AGPL-3.0-or-later
// The editor's own rules on made-up data; tests/test_mod_editor.py runs it. No game file is needed.
import assert from "node:assert/strict";
import {writeFileSync} from "node:fs";
import {Bundle, lz4Decode, lz4Encode} from "../mod-editor/bundle.js";
import {decodeBlock, decodeImage, encodeBlock, encodeChanges} from "../mod-editor/astc.js";
import {partners} from "../mod-editor/body.js";
import {held, limitOf, ribsFor} from "../mod-editor/figure.js";
import {stages} from "../mod-editor/look.js";
import {multiply, Model, colorRule, recolor, shape, swaysOf, swingKind, SWAY, toLab, toRgb} from "../mod-editor/model.js";
import {View} from "../mod-editor/view.js";
import {build, fileName, neededFiles} from "../mod-editor/worker.js";
import {readZip, writeZip} from "../mod-editor/zip.js";
import {CAB, encode, outfit, person} from "./made_up_outfit.mjs";

const near = (a, b, by = 1e-5) => assert.ok(Math.abs(a - b) < by, `${a} is not ${b}`), points = model => { // The points of the mesh on the present bones.
  const [mesh] = model.meshes, world = model.world(); return Array.from({length: mesh.count}, (_, i) => { const joint = mesh.joints[i * 4], m = multiply(world.get(mesh.bones[joint]), mesh.bind[joint]), [x, y, z] = mesh.positions.subarray ? mesh.positions.subarray(i * 3, i * 3 + 3) : mesh.positions.slice(i * 3, i * 3 + 3); return [0, 1, 2].map(k => m[k] * x + m[4 + k] * y + m[8 + k] * z + m[12 + k]); }).flat(); };

// LZ4, also for repeated and for random bytes.
for (const make of [i => i & 7, i => (i * 2654435761 >>> 24), i => i % 97 ^ i >> 9, () => 0]) { const raw = Uint8Array.from({length: 70001}, (_, i) => make(i)), packed = lz4Encode(raw); if (packed) { assert.ok(packed.length < raw.length); assert.deepEqual(lz4Decode(packed, raw.length), raw); } }
assert.throws(() => lz4Decode(new Uint8Array([0x10, 1, 9, 0]), 40), /bundle_block_invalid/);

// A bundle keeps every byte that no edit touches.
{ const raw = person(), bundle = new Bundle(raw), again = new Bundle(bundle.save()); assert.deepEqual(again.nodes[0].bytes, bundle.nodes[0].bytes); assert.equal(new Bundle(bundle.save(9)).assets[0].platform, 9); assert.equal(bundle.assets[0].platform, 13);
  assert.throws(() => new Bundle(raw.slice(0, -1)), /bundle_length_differs/); assert.throws(() => new Bundle(encode("PK\0")), /bundle_signature_invalid/); }

// New names of another length, and another inner name.
{ const model = new Model(new Bundle(person())), name = "mdl_chr_a-much-longer-name-00_body"; model.rename(name, CAB.replace("0011", "ffee")); const bundle = new Bundle(model.bundle.save()), assets = bundle.assets[0], row = assets.read(assets.objects.find(item => item.type === "AssetBundle"));
  assert.deepEqual([row.m_Name, row.m_Container[0].first, row.m_AssetBundleName, row.after, row.m_Container[0].second.asset.m_PathID], [name, name, name, 77, 101n]); assert.equal(bundle.nodes[0].path, CAB.replace("0011", "ffee")); assert.equal(new Model(bundle).bones.size, 5); }

// An outfit on a larger person is the larger outfit, and stays so after saving.
{ const small = person(), large = person({hips: 1.5, skirt: .15, cloth: .075}), model = new Model(new Bundle(small)), wearer = new Model(new Bundle(large)); shape(model, {kind: "body", donor: "x"}, wearer); const wanted = points(wearer); points(model).forEach((v, i) => near(v, wanted[i]));
  model.commit(); const saved = new Model(new Bundle(model.bundle.save())); points(saved).forEach((v, i) => near(v, wanted[i])); near(saved.meshes[0].renderer.m_AABB.m_Extent.x, 1.2); }

// The simple bodies that keep the cloth off belong to the cut of the outfit. The outfit in whose place it goes may have others.
{ const [model, wearer] = [person(), person({hips: 1.5})].map(file => new Model(new Bundle(file))), ball = size => ({kind: "ActorSwingStaticBone", bone: "Hips", value: {staticCollider: {vector3_A: {x: 0, y: size, z: 0}, vector3_B: {x: 0, y: 0, z: 0}, float_A: size, float_B: size}}});
  model.scripts.push(ball(.05)); wearer.scripts.push(ball(.08)); shape(model, {kind: "body", donor: "x"}, wearer); model.commit(); assert.deepEqual(model.scripts.at(-1), ball(.05)); }

// The chest is told apart left from right and can be held to the bust alone; it reaches as far as the other girths.
{ const model = new Model(new Bundle(person())), before = points((model.reset(), model));
  shape(model, {kind: "body", measure: {chestLeft: .4, chestRight: -.2, chestRibs: 0}}); // This figure has no bust joints and nothing to grow by: the three pass through and move nothing.
  points(model).forEach((value, i) => near(value, before[i]));
  assert.deepEqual(limitOf("chest"), [-.6, 1]); near(held("chest", 3), 1); near(held("chest", -3), -.6);
  // Inside what the table measured for her the ribs follow as the idols' own bodies do; past it they stay where the largest of them has them.
  near(ribsFor("suz-idol-00", .2), .56); near(ribsFor("suz-idol-00", 1), .56 * (Math.exp(.112 + .137) - 1)); near(ribsFor("hrk-idol-00", .5), .56 * .15 / .5); near(ribsFor("suz-idol-00", 0), .56); }

// Length, measures and sway: only the parts they name change, and a measure has a limit.
{ const model = new Model(new Bundle(person())), before = points((model.reset(), model)); shape(model, {kind: "body", length: {skirt: 1.4}, measure: {hip: 9}}); const after = points(model);
  near(after[1], before[1]); near(after[2], before[2]); near(after[4], before[4]); near(before[9], .25); near(after[9], .1 + (.1 + .05) * 1.4); // No joints of the hips in this figure: nothing to measure.
  model.swing({skirt: {soft: 1, range: 1}}); model.commit(); const saved = new Model(new Bundle(model.bundle.save())), row = saved.swings().get("skirt")[0].value; near(row.damping, .1); near(row.stiffness, .01); assert.deepEqual([row.limitInfo.axisX.x, row.limitInfo.axisX.y], [-20, 40]); shape(saved, {kind: "body"}); points(saved).forEach((v, i) => near(v, after[i])); }
{ const model = new Model(new Bundle(person())); shape(model, {kind: "body"}); model.commit(); assert.deepEqual(model.bundle.save(), new Bundle(person()).save()); } // No edit, no change.
// Hanging parts: one strand of two bones in the made-up skirt. Changes for the kind and for the strand add up; old recipes keep their meaning.
{ const near4 = (a, b) => near(a, b, 1e-4), open = () => { const model = new Model(new Bundle(person())); return model; }, at = sway => { const model = open(); shape(model, {kind: "body", sway}); return model.world().get(model.byName.get("LeftFrontSkirt2_S").id); }, plain = at({}), {strands} = {strands: open().strands()};
  assert.deepEqual(strands.map(({name, kind}) => [name, kind]), [[strands[0].name, "skirt"]]); const name = "skirt/" + strands[0].name; assert.deepEqual(swaysOf({length: {skirt: 1.2, other: .5}, swing: {skirt: {soft: .5, range: 0}}, sway: {skirt: {soft: .2}}}), {skirt: {length: .19999999999999996, soft: .7}, charm: {length: -.5}, strap: {length: -.5}, sock: {length: -.5}, wing: {length: -.5}, other: {length: -.5}});
  if (strands[0].rows.length > 1) { near4(at({skirt: {length: .3}})[12] - plain[12], (plain[12] - .1) * .3); near4(at({skirt: {length: .1}, [name]: {length: .2}})[12], at({skirt: {length: .3}})[12]); }
  const model = open(); model.swing({skirt: {soft: 5}}); near(model.swings().get("skirt")[0].value.damping, .1); assert.deepEqual(Object.keys(SWAY), ["length", "thick", "flare", "soft", "spring", "mass", "range", "ball"]); }
assert.deepEqual(["LeftUpLegOutSideSkin1_S", "LeftFrontSkirtAccessory1_S", "RightNeckLace1_S", "LeftLegWear1_S", "LeftFootShoelace1_S", "LeftElbow1_S", "RightHairRibbon1_S", "MiddleNeckTie2_S", "LeftFrontEarring1_S"].map(swingKind), ["other", "charm", "necklace", "sock", "strap", "other", "ribbon", "tie", "ear"]);
assert.deepEqual(["LeftBackBow1_S", "FurisodeA2_S", "CenterBackHair1_S", "LeftHip1_S"].map(swingKind), ["ribbon", "sleeve", "hair", "other"]);

// ASTC: what the encoder writes, the decoder reads back closely; untouched blocks keep their bytes.
// The floor of 36 dB is for this artificial pattern; pictures of the game reach 41 to 51 dB.
for (const [block, width, height, least] of [[6, 100, 64, 36], [4, 64, 40, 36]]) {
  const pixels = new Uint8ClampedArray(width * height * 4); for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) pixels.set([x * 255 / width, y * 255 / height, 128 + 100 * Math.sin((x + y) / 9), y < 20 ? 255 : 90 + x], (y * width + x) * 4);
  const raw = new Uint8Array(Math.ceil(width / block) * Math.ceil(height / block) * 16), empty = pixels.map(v => v ^ 1); assert.equal(encodeChanges(raw, empty, pixels, width, height, block, block), raw.length / 16); const back = decodeImage(raw, width, height, block, block); let error = 0; pixels.forEach((v, i) => { error += (v - back[i]) ** 2; }); const quality = 10 * Math.log10(65025 * pixels.length / error); assert.ok(quality > least, `ASTC ${block}: ${quality}`);
  const changed = back.slice(), copy = raw.slice(); changed[0] ^= 64; assert.equal(encodeChanges(copy, back, changed, width, height, block, block), 1); assert.deepEqual(copy.subarray(16), raw.subarray(16)); if (process.argv[2]) writeFileSync(`${process.argv[2]}/astc${block}.bin`, raw); }
{ const flat = new Uint8Array(144).map((_, i) => [10, 200, 30, 255][i & 3]), out = new Uint8Array(16), back = new Uint8Array(144); encodeBlock(flat, 6, 6, out); decodeBlock(out, 6, 6, back); assert.deepEqual(back, flat); decodeBlock(new Uint8Array(16), 6, 6, back); assert.deepEqual([...back.subarray(0, 4)], [255, 0, 255, 255]); }

// Colours: the chosen cloth changes with its shades, skin and other colours stay.
{ const rule = colorRule({from: [240, 239, 248], to: [214, 40, 57], range: .08}), row = new Uint8ClampedArray([240, 239, 248, 255, 200, 198, 212, 9, 252, 219, 206, 255, 236, 160, 140, 255, 40, 80, 220, 255]), before = row.slice(); recolor(row, row, [rule]);
  assert.ok(row[0] > 200 && row[1] < 60 && row[4] < row[0] && row[4] > 150 && row[7] === 9); assert.deepEqual([...row.subarray(8)], [...before.subarray(8)]); const skin = before.slice(); recolor(skin, skin, [colorRule({from: [252, 219, 206], to: [120, 80, 60], range: .06})]); assert.ok(skin[8] < 160); }
for (const color of [[0, 0, 0], [255, 255, 255], [12, 200, 90]]) toRgb(...toLab(...color)).forEach((v, i) => near(v, color[i], 1.01));

// The game's shader text: both stages without the lines for desktop drivers and without the filling after the end.
{ const part = body => `#version 300 es\n#define UNITY_SUPPORTS_UNIFORM_LOCATION 1\n#if A\n#endif\n${body}\n`, wanted = part("x").replace("LOCATION 1", "LOCATION 0"); assert.deepEqual(stages(`#ifdef VERTEX\n${part("x")}#endif\n#ifdef FRAGMENT\n${part("y")}#endif\n\0\u00ff\u0001`), [wanted, wanted.replace("x\n", "y\n")]); }

// An outfit beside the original: files of its own, which Unity can open together with those of the original.
{ const recipe = {kind: "body", asset: "aa-idol-00", beside: "1a2b3c4d", colors: [], sway: {}, measure: {}}, names = neededFiles(recipe), files = Object.fromEntries(Object.keys(names).map(key => [key, person()])), inner = raw => new Bundle(raw).nodes.map(node => node.path);
  assert.deepEqual(names, {original: "mdl_chr_aa-idol-00_body", thumb: "img_cos_thumb_aa-idol-00", figure: "spi_sd_chr_cos_aa-idol-00", figureAtlas: "spi_sd_chr_cos_aa-idol-00.atlas", figureBones: "spi_sd_chr_cos_aa-idol-00.skl"});
  const made = build({recipe, files, images: {}, platform: "ios"}); assert.deepEqual(made.map(([name]) => name), Object.values(names).map(name => name.replace("idol-00", "idol-00-m1a2b3c4d"))); assert.equal(new Set(made.map(([, raw]) => inner(raw)[0])).size, 5);
  for (const [name, raw] of made) { const bundle = new Bundle(raw), [assets] = bundle.assets, value = assets.read(assets.objects.find(row => row.type === "AssetBundle")); assert.deepEqual([value.m_Name, value.m_AssetBundleName, value.m_Container.map(row => row.first)], [name, name, [name]]); assert.notDeepEqual(inner(raw), inner(person())); }
  // Without its small figure it has only the model and its picture; a hair never has one.
  delete files.figureBones; assert.equal(build({recipe, files, images: {}, platform: "android"}).length, 2); assert.deepEqual(Object.keys(neededFiles({...recipe, kind: "hair"})), ["original", "thumb"]);
  assert.equal(build({recipe: {...recipe, beside: undefined}, files: {original: person()}, images: {}, platform: "android"})[0][0], fileName({asset: "aa-idol-00"}, names.original)); }
// The size of a part: the bone itself and everything that hangs under it, which the game reads from the file.
{ const plain = new Model(new Bundle(outfit())), made = build({recipe: {v: 1, kind: "body", asset: "aa-idol-00", colors: [], sway: {}, measure: {}, cut: {}, grafts: [], bone: {head: .5, LeftBackBow1_S: -.5, Nothing1_S: 1}},
    files: {original: outfit()}, images: {}, platform: "android"}), after = new Model(new Bundle(made[0][1]));
  near(after.byName.get("Head").s.x, 1.5); near(after.byName.get("Head").s.z, 1.5); near(after.byName.get("LeftBackBow1_S").s.y, .5); near(after.byName.get("RightBackBow1_S").s.y, 1);
  const under = model => model.world().get(model.byName.get("LeftBackBow2_S").id)[13]; // What hangs under a smaller bone comes in with it.
  assert.ok(under(after) > under(plain) && under(after) < under(plain) + .06);
  const same = new Model(new Bundle(build({recipe: {v: 1, kind: "body", asset: "aa-idol-00", colors: [], sway: {}, measure: {}, cut: {}, grafts: [], bone: {}}, files: {original: outfit()}, images: {}, platform: "android"})[0][1]));
  near(same.byName.get("Head").s.x, 1); near(under(same), under(plain)); }

// A finished mod copied to another idol: the file of the one it came from carries her name, so it is renamed to this outfit's own.
{ const recipe = {v: 1, kind: "body", asset: "aa-idol-01", baked: true, rename: true}, named = raw => { const [assets] = new Bundle(raw).assets, value = assets.read(assets.objects.find(row => row.type === "AssetBundle")); return [value.m_Name, value.m_Container.map(row => row.first)]; };
  const made = build({recipe, files: {original: person()}, images: {}, platform: "android"}); assert.deepEqual(made.map(([name]) => name), ["mdl_chr_aa-idol-01_body"]);
  assert.deepEqual(named(made[0][1]), ["mdl_chr_aa-idol-01_body", ["mdl_chr_aa-idol-01_body"]]);
  const kept = build({recipe: {...recipe, rename: undefined}, files: {original: person()}, images: {}, platform: "android"}); assert.deepEqual(named(kept[0][1])[0], "mdl_chr_aa-idol-00_body"); }
assert.deepEqual(neededFiles({kind: "hair", asset: "a", donor: "b"}), {original: "mdl_chr_a_hair", donor: "mdl_chr_b_hair", thumb: "img_hair_thumb_a", otherThumb: "img_hair_thumb_b"});
{ const files = new Map([["mod.json", encode("{}")], ["한글.bundle", Uint8Array.from({length: 999}, (_, i) => i)]]), raw = writeZip(files); assert.deepEqual([...await readZip(raw)].map(([name, data]) => [name, [...data]]), [...files].map(([name, data]) => [name, [...data]])); await assert.rejects(readZip(raw.slice(0, 80)), /mod_invalid/); if (process.argv[2]) writeFileSync(`${process.argv[2]}/mod.zip`, raw); }
// Points that move reach the graphics chip: with their directions for a changed outfit, alone for a face that smiles.
{ const sent = [], gl = {ARRAY_BUFFER: 1, bindBuffer: (_, buffer) => { sent.at = buffer; }, bufferSubData: (_, start, data) => sent.push([sent.at, data])}, view = {gl, parts: [{layer: "face", source: ["points", "ways", "along"]}, {layer: "body", source: ["other"]}]}, positions = new Float32Array(3), normals = new Float32Array(3), tangents = new Float32Array(4);
  View.prototype.moveLayer.call(view, "face", [{positions}]); assert.deepEqual(sent.slice(), [["points", positions]]); View.prototype.moveLayer.call(view, "face", [{positions, normals, tangents}]); assert.deepEqual(sent.slice(1).map(row => row[0]), ["points", "ways", "along"]); }
// What else moves: flesh of the body, the balls of the body and the links of a skirt. Flesh swings less, or as on another outfit, never more.
{ const raw = outfit({strands: ["LeftHip", "LeftUpLegOutSideSkin", "LeftBackBow"]}), open = () => new Model(new Bundle(raw)), value = (model, bone, kind = "ActorSwingDynamicBone") => model.scripts.find(row => row.kind === kind && row.bone === bone).value;
  const saved = (sway, feel) => { const model = open(); if (feel) model.feel = feel; model.swing(sway); model.commit(); return new Model(new Bundle(model.bundle.save())); };
  assert.deepEqual(open().others().map(({kind, name, rows}) => [kind, name, rows.length]), [["hip", "LeftHip1_S", 3], ["flesh", "LeftUpLegOutSideSkin1_S", 3], ["collider", "Hips", 1], ["link", "Hips", 1]]); assert.deepEqual(open().strands().map(row => row.kind), ["ribbon"]);
  const own = value(saved({}), "LeftHip1_S"); // Softer: more damping and less stiffness. The numbers themselves are the tuning, which is free to move.
  let model = saved({hip: {soft: 1, spring: 1, range: 1}}); assert.ok(value(model, "LeftHip1_S").damping > own.damping); assert.ok(value(model, "LeftHip1_S").stiffness < own.stiffness); assert.ok(value(model, "LeftHip1_S").spring > own.spring); assert.equal(value(model, "LeftHip1_S").limitInfo.axisX.y, 30);
  model = saved({hip: {soft: -.5, spring: -.5}}); assert.ok(value(model, "LeftHip1_S").damping < own.damping); assert.ok(value(model, "LeftHip1_S").stiffness > own.stiffness); assert.ok(value(model, "LeftHip1_S").spring < own.spring); near(value(model, "LeftBackBow1_S").damping, own.damping); near(value(model, "LeftUpLegOutSideSkin1_S").damping, own.damping);
  model = saved({hip: {soft: -1}}); assert.deepEqual(["LeftHip1_S", "LeftHip2_S"].map(bone => value(model, bone).m_Enabled), [0, 0]); assert.equal(value(model, "LeftBackBow1_S").m_Enabled, 1);
  model = saved({"hip/LeftHip1_S": {ball: 1}}); near(value(model, "LeftHip1_S").dynamicCollider.float_A, .02);
  model = saved({collider: {ball: 1}, link: {ball: -1}}); near(value(model, "Hips", "ActorSwingStaticBone").staticCollider.float_A, .1); assert.equal(value(model, "Hips", "ActorSwingChain").chains.layers[0].active, 0);
  model = saved({link: {ball: .5}}); near(value(model, "Hips", "ActorSwingChain").chains.layers[0].radius, .04);
  const other = open(); value(other, "LeftHip1_S").damping = .1; model = saved({}, other); near(value(model, "LeftHip1_S").damping, .1); near(value(model, "LeftHip2_S").damping, .4); near(value(model, "LeftBackBow1_S").damping, .4); model = saved({hip: {soft: -.5}}, other); near(value(model, "LeftHip1_S").damping, .05);
  const live = open(); live.tuned = {collider: {ball: 1}}; near(live.swayOf(live.scripts.find(row => row.kind === "ActorSwingStaticBone")).staticCollider.float_A, .1); live.tuned = {}; near(live.swayOf(live.scripts.find(row => row.kind === "ActorSwingStaticBone")).staticCollider.float_A, .05);
  const none = open(); none.swing({}); none.commit(); assert.deepEqual(none.bundle.save(), new Bundle(raw).save()); assert.equal(neededFiles({kind: "body", asset: "aa-idol-00", feel: "bb-idol-00"}).feel, "mdl_chr_bb-idol-00_body"); }

// The partner of a point on the other idol's outfit is the point at the very same place of the pictures, however far the bodies differ there.
// A neighbour that stands nearer in space is another point: taking it folded the triangles between them flat or over (a chest of a swimsuit).
{ const a = {count: 3, uv: Float32Array.of(.5, .5, .2, .2, .8, .8)}, from = Float32Array.of(0, 1, .1, .1, 1, .1, 0, 0, 0);
  const b = {count: 5, uv: Float32Array.of(.5, .5, .501, .5, .2, .2, .2, .2, .8, .8)}, to = Float32Array.of(0, 1, .14, 0, 1, .102, .1, 1, .1, -.1, 1, .1, 0, 0, .07);
  assert.deepEqual([...partners(a, from, b, to)], [0, 2, -1]); } // Four centimetres off at the same place; of the two halves of a mirrored picture, the near one; seven centimetres off, no partner.

console.log("editor rules hold");
