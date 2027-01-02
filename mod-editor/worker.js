// SPDX-License-Identifier: AGPL-3.0-or-later
// The slow work beside the page: reading pictures and making the finished files.
import {Bundle} from "./bundle.js";
import {decodeImage} from "./astc.js";
import {compareBodies} from "./body.js";
import {apply, goneIn} from "./cut.js";
import {resize} from "./bones.js";
import {askOf, even} from "./even.js";
import {blushed} from "./face.js";
import {graft} from "./graft.js";
import {band, bandsOf, grow, larger} from "./grow.js";
import {encodePng} from "./png.js";
import {putMeshes, sceneOf} from "./exchange.js";
import {readFbx, writeFbx} from "./fbx.js";
import {readGlb, writeGlb} from "./glb.js";
import {writeLine} from "./line.js";
import {Model, colorRule, outlines, paint, pictures, recolor, reshade, sameCut, shape, smaller, swaysOf, takePictures} from "./model.js";

const PLATFORM = {android: 13, ios: 9};
const thumbOf = bundle => { const assets = bundle.assets[0], t = assets.read(assets.objects.find(row => row.type === "Texture2D")); return {width: t.m_Width, height: t.m_Height, block: t.m_TextureFormat === 50 ? 6 : t.m_TextureFormat === 48 ? 4 : 0, raw: t.m_StreamData.size ? bundle.stream(t.m_StreamData) : t["image data"]}; };

const freshCab = () => "CAB-" + [...crypto.getRandomValues(new Uint8Array(16))].map(v => v.toString(16).padStart(2, "0")).join("");
/** The name of a file of the mod. An outfit beside the original (``recipe.beside`` is its mark) has files of its own; the server reads the same form. */
export const fileName = (recipe, name) => recipe.beside ? name.replace(recipe.asset, `${recipe.asset}-m${recipe.beside}`) : name;
/** The small figure, whose name the game also uses for the picture of an outfit. */
const FIGURE = {figure: "", figureAtlas: ".atlas", figureBones: ".skl"};

/** The files that a recipe needs, by the name under which ``build`` expects them. */
export function neededFiles(recipe) {
  const model = asset => `mdl_chr_${asset}_${recipe.kind}`, picture = asset => `img_${recipe.kind === "body" ? "cos" : "hair"}_thumb_${asset}`, other = recipe.paint ?? recipe.donor;
  return {original: model(recipe.asset), ...recipe.donor && {donor: model(recipe.donor)}, ...recipe.paint && {paint: model(recipe.paint)}, ...recipe.feel && {feel: model(recipe.feel)}, ...Object.fromEntries((recipe.grafts ?? []).map(({id, asset}) => ["graft" + id, model(asset)])), ...recipe.kind !== "face" && {thumb: picture(recipe.asset)}, ...recipe.beside && recipe.kind === "body" && Object.fromEntries(Object.entries(FIGURE).map(([key, end]) => [key, `spi_sd_chr_cos_${recipe.asset}${end}`])), ...other && {otherThumb: picture(other)}};
}

/** Another idol's outfit and colours in the place of the own ones, still without any other edit. */
function dressed({recipe, files}) {
  const bundle = new Bundle(files.donor ?? files.original); let model = new Model(bundle);
  if (files.donor || recipe.rename) { model.rename(`mdl_chr_${recipe.asset}_${recipe.kind}`, freshCab()); model = new Model(bundle); } // ``rename``: the file of another idol's mod, copied to this outfit.
  if (files.paint) { const other = new Model(new Bundle(files.paint)); if (!sameCut(model, other)) throw new Error("editor_cut_differs"); takePictures(model, other); } return {bundle, model};
}
/** The outfit with the parts of others on it, as a file that all further edits start from. It fits the wearer already.
 *  ``body``: the difference of the bodies for another outfit; ``bodies``: the same for each part, by its number. */
export function assemble({recipe, files, body, bodies = {}}) {
  const {bundle, model} = dressed({recipe, files}); if (files.donor) shape(model, {kind: recipe.kind, asset: recipe.asset, donor: recipe.donor}, new Model(new Bundle(files.original)), body); if (files.donor) model.commit();
  if (files.paint) for (const mesh of model.meshes) { const lines = outlines(mesh, {}); if (lines) mesh.paint(lines); }
  for (const {id, asset, faces, place} of recipe.grafts ?? []) if (files["graft" + id]) graft(bundle, {raw: files["graft" + id], faces, place, number: id, body: bodies[id]}); else throw new Error("mod_original_missing"); return bundle;
}

export function build({recipe, files, images, platform, body, bodies, icon}, progress) {
  const parts = recipe.grafts?.length > 0, start = parts ? {bundle: assemble({recipe, files, body, bodies})} : dressed({recipe, files}), {bundle} = start, model = enlarged(bundle, start.model, recipe.size, files.grown) ?? start.model ?? new Model(bundle), rules = (recipe.colors ?? []).map(colorRule);
  shape(model, recipe, files.donor && !parts ? new Model(new Bundle(files.original)) : null, body); resize(model, recipe.bone); if (files.feel) model.feel = new Model(new Bundle(files.feel)); model.swing(swaysOf(recipe)); model.commit();
  if (recipe.hidden?.length || recipe.cut) model.meshes.forEach((mesh, i) => { if (apply(mesh, goneIn(recipe, model, i))) mesh.cut(mesh.parts); });
  if (rules.length || files.paint && !parts || Object.keys(images).length) for (const mesh of model.meshes) { const lines = outlines(mesh, {rules, images}); if (lines) mesh.paint(lines); }
  const wish = askOf(model, recipe), evened = wish ? evenOut(wish, images) : new Map();
  for (const [texture, rows] of redden(model, recipe, images)) evened.set(texture, rows);
  if (rules.length || Object.keys(images).length || evened.size) paint(model, {rules, images, evened}, progress);
  writeLine(model, recipe); const out = [], names = neededFiles(recipe), give = (name, file) => { if (recipe.beside) file.rename(fileName(recipe, name), freshCab()); out.push([fileName(recipe, name), file.save(PLATFORM[platform])]); };
  give(names.original, bundle);
  if (files.thumb && icon) { const picture = new Bundle(files.thumb), to = thumbOf(picture); if (to.block) { const {width, height, block} = to, pixels = new Uint8ClampedArray(width * height * 4); // A new picture, from the bottom as Unity keeps it.
      for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) { const from = (Math.floor((height - 1 - y) * icon.size / height) * icon.size + Math.floor(x * icon.size / width)) * 4; for (let k = 0; k < 4; k++) pixels[(y * width + x) * 4 + k] = icon.pixels[from + k]; }
      paint({materials: [{slots: {_BaseMap: {name: "icon", block, levels: [{width, height, raw: to.raw.subarray(0, Math.ceil(width / block) * Math.ceil(height / block) * 16)}]}}}]}, {images: {icon: pixels}}); give(names.thumb, picture); } }
  else if (files.thumb && (files.otherThumb || rules.length)) { const picture = new Bundle(files.thumb), to = thumbOf(picture), from = files.otherThumb && thumbOf(new Bundle(files.otherThumb));
    if (from && from.raw.length === to.raw.length && from.block === to.block) to.raw.set(from.raw); if (rules.length && to.block) paintThumb(to, rules); give(names.thumb, picture); }
  if (recipe.beside) { if (files.thumb && out.length === 1) give(names.thumb, new Bundle(files.thumb)); if (Object.keys(FIGURE).every(key => files[key])) for (const key of Object.keys(FIGURE)) give(names[key], new Bundle(files[key])); }
  return out;
}
/** The share of an outfit's pictures that a recipe's colours change, from their small sizes. */
export function touched({raw, colors}) {
  const rules = colors.map(colorRule); let all = 0, hit = 0;
  for (const {base} of pictures(new Model(new Bundle(raw)))) { const level = base.levels.find(row => Math.max(row.width, row.height) <= 256) ?? base.levels.at(-1), before = decodeImage(level.raw, level.width, level.height, base.block, base.block), after = before.slice(); recolor(after, after, rules);
    for (let i = 0; i < before.length; i += 4) { all++; if (Math.abs(before[i] - after[i]) + Math.abs(before[i + 1] - after[i + 1]) + Math.abs(before[i + 2] - after[i + 2]) > 6) hit++; } }
  return all ? hit / all : 0;
}
/** The difference of two bodies (body.js) from the files of the outfit, of the wearer, and of pairs in the same cut. */
export function compare({donor, original, pairs}) { const open = raw => new Model(new Bundle(raw.slice())), model = open(donor); model.reset(); model.fit(open(original)); return compareBodies(model, pairs.map(pair => pair.map(open))); }
/** The finished file of an outfit as a GLB or FBX file, with the pictures of its lit side. */
export async function exportModel({raw, name, format}) {
  const model = new Model(new Bundle(raw)), pictures = new Map(); model.reset();
  for (const texture of new Set(model.materials.map(material => material.slots._BaseMap))) if (texture?.block) { const {width, height, block, levels: [level]} = texture, pixels = decodeImage(level.raw, width, height, block, block), rows = new Uint8Array(pixels.length); for (let y = 0; y < height; y++) rows.set(pixels.subarray((height - 1 - y) * width * 4, (height - y) * width * 4), y * width * 4); pictures.set(texture.name, await encodePng(rows, width, height)); }
  return (format === "fbx" ? writeFbx : writeGlb)(sceneOf(name, model), pictures);
}
/** The finished file of an outfit with the model of a GLB or FBX file in place of its own. */
export function importModel({raw, file}) {
  const {parts, pictures} = (file[0] === 0x67 && file[1] === 0x6c ? readGlb : readFbx)(file), bundle = new Bundle(raw), model = new Model(bundle); model.reset(); const unknown = putMeshes(model, parts), textures = new Map(model.materials.map(material => [material.name, material.slots._BaseMap]));
  return {raw: bundle.save(), unknown, points: parts.reduce((sum, part) => sum + part.points.length / 3, 0), triangles: parts.reduce((sum, part) => sum + part.triangles.length / 3, 0), pictures: [...pictures].filter(([name]) => textures.get(name)?.block).map(([name, picture]) => ({texture: textures.get(name).name, ...picture}))};
}
/** The model again with larger pictures, or nothing when none are wanted. ``size``: {name of a lit side: how many times}; its shade goes along. ``grown`` has what the page made already. */
function enlarged(bundle, model, size, grown = {}) {
  if (!Object.keys(size ?? {}).length) return null; const found = {}; for (const {base, shade} of pictures(model ?? new Model(bundle))) if (size[base.name] > 1) for (const texture of [base, shade]) if (texture) { const by = size[base.name], bands = grown[texture.name] ? [grown[texture.name]] : bandsOf(texture, by).map(band), raw = new Uint8Array(bands.reduce((sum, part) => sum + part.length, 0)); let at = 0; for (const part of bands) { raw.set(part, at); at += part.length; } found[texture.name] = {by, raw}; }
  grow(bundle, found); return new Model(bundle);
}
/** The pictures of a face with the blush of the recipe: [before, after] by texture. */
function redden(model, {blush}, images) { return new Map(blush ? blushed(model, blush, texture => images[texture.name] ?? decodeImage(texture.levels[0].raw, texture.width, texture.height, texture.block, texture.block)).map(({texture, before, after}) => [texture, [before, after]]) : []); }
/** Takes the painted shade out of the pictures that ``askOf`` names; ``images`` holds those that were replaced. Gives [before, after] by texture. */
function evenOut({nets, by, how, pictures}, images) {
  const read = texture => texture && {width: texture.width, height: texture.height, pixels: images[texture.name] ?? decodeImage(texture.levels[0].raw, texture.width, texture.height, texture.block, texture.block)}, used = new Set(nets.flatMap(net => net.parts.map(part => part.picture))), sets = pictures.map((row, i) => used.has(i) ? {base: read(row.base), shade: read(row.shade), form: read(row.form)} : null), out = new Map();
  for (const [i, made] of Object.entries(even({pictures: sets, nets, by, how}))) for (const [key, pixels] of Object.entries(made)) out.set(pictures[i][key], [sets[i][key].pixels, pixels]); return out;
}
function paintThumb(thumb, rules) { const level = {width: thumb.width, height: thumb.height, raw: thumb.raw.subarray(0, Math.ceil(thumb.width / thumb.block) * Math.ceil(thumb.height / thumb.block) * 16)}; paint({materials: [{slots: {_BaseMap: {name: "", block: thumb.block, levels: [level]}}}]}, {rules}); }

const JOBS = {
  decode: ({raw, width, height, block}) => { const pixels = decodeImage(raw, width, height, block, block); return [pixels, [pixels.buffer]]; },
  thumb: ({raw}) => { const {width, height, block, raw: data} = thumbOf(new Bundle(raw)); const pixels = decodeImage(data, width, height, block, block); return [{pixels, width, height}, [pixels.buffer]]; },
  compare: data => { const found = compare(data); return [found, found ? [found.moves.buffer] : []]; },
  exportModel: async data => { const file = await exportModel(data); return [file, [file.buffer]]; },
  even: ({wish, images}) => { const found = [...evenOut(wish, images)].map(([texture, [, pixels]]) => ({name: texture.name, pixels})); return [found, found.map(row => row.pixels.buffer)]; },
  band: data => { const raw = band(data); return [raw, [raw.buffer]]; },
  scale: ({pixels, width, height, by}) => { let out = by > 1 ? larger(pixels, width, height, by) : pixels; for (let w = width, h = height, left = by; left < 1; left *= 2, w >>= 1, h >>= 1) out = smaller(out, w, h); return [out, [out.buffer]]; },
  reshade: data => { const pixels = reshade(data); return [pixels, [pixels.buffer]]; },
  importModel: data => { const found = importModel(data); return [found, [found.raw.buffer, ...found.pictures.map(row => row.data.buffer)]]; },
  touched: data => [touched(data), []],
  assemble: data => { const raw = assemble(data).save(); return [raw, [raw.buffer]]; },
  build: (data, progress) => { const objects = build(data, progress); return [objects, objects.map(([, raw]) => raw.buffer)]; },
  convert: ({files, platform}) => { const objects = files.map(([name, raw]) => [name, new Bundle(raw).save(PLATFORM[platform])]); return [objects, objects.map(([, raw]) => raw.buffer)]; },
};
if (typeof self !== "undefined" && "onmessage" in self && typeof document === "undefined") self.onmessage = async ({data: {id, job, data}}) => {
  try { const [value, move] = await JOBS[job](data, share => self.postMessage({id, share})); self.postMessage({id, value}, move); }
  catch (error) { self.postMessage({id, error: String(error?.message ?? error), detail: error?.detail}); } };
export {pictures};
