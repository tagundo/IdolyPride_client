// SPDX-License-Identifier: AGPL-3.0-or-later
// The slow work beside the page: reading pictures and making the finished files.
import {Bundle} from "./bundle.js";
import {decodeImage} from "./astc.js";
import {compareBodies} from "./body.js";
import {Model, colorRule, paint, pictures, sameCut, shape, takePictures} from "./model.js";

const PLATFORM = {android: 13, ios: 9};
const thumbOf = bundle => { const assets = bundle.assets[0], t = assets.read(assets.objects.find(row => row.type === "Texture2D")); return {width: t.m_Width, height: t.m_Height, block: t.m_TextureFormat === 50 ? 6 : t.m_TextureFormat === 48 ? 4 : 0, raw: t.m_StreamData.size ? bundle.stream(t.m_StreamData) : t["image data"]}; };

/** The files that a recipe needs, by the name under which ``build`` expects them. */
export function neededFiles(recipe) {
  const model = asset => `mdl_chr_${asset}_${recipe.kind}`, picture = asset => `img_${recipe.kind === "body" ? "cos" : "hair"}_thumb_${asset}`, other = recipe.paint ?? recipe.donor;
  return {original: model(recipe.asset), ...recipe.donor && {donor: model(recipe.donor)}, ...recipe.paint && {paint: model(recipe.paint)}, thumb: picture(recipe.asset), ...other && {otherThumb: picture(other)}};
}

export function build({recipe, files, images, platform, body}, progress) {
  const own = files.donor ?? files.original, bundle = new Bundle(own); let model = new Model(bundle); const rules = (recipe.colors ?? []).map(colorRule);
  if (files.donor) { const letters = crypto.getRandomValues(new Uint8Array(16)); model.rename(`mdl_chr_${recipe.asset}_${recipe.kind}`, "CAB-" + [...letters].map(v => v.toString(16).padStart(2, "0")).join("")); model = new Model(bundle); }
  if (files.paint) { const other = new Model(new Bundle(files.paint)); if (!sameCut(model, other)) throw new Error("editor_cut_differs"); takePictures(model, other); }
  shape(model, recipe, files.donor ? new Model(new Bundle(files.original)) : null, body); model.swing(recipe.swing ?? {}); model.commit();
  if (rules.length || Object.keys(images).length) paint(model, {rules, images}, progress);
  const out = [[`mdl_chr_${recipe.asset}_${recipe.kind}`, bundle.save(PLATFORM[platform])]];
  if (files.thumb && (files.otherThumb || rules.length)) { const picture = new Bundle(files.thumb), to = thumbOf(picture), from = files.otherThumb && thumbOf(new Bundle(files.otherThumb));
    if (from && from.raw.length === to.raw.length && from.block === to.block) to.raw.set(from.raw); if (rules.length && to.block) paintThumb(to, rules); out.push([neededFiles(recipe).thumb, picture.save(PLATFORM[platform])]); }
  return out;
}
/** The difference of two bodies (body.js) from the files of the outfit, of the wearer, and of pairs in the same cut. */
export function compare({donor, original, pairs}) { const open = raw => new Model(new Bundle(raw.slice())), model = open(donor); model.reset(); model.fit(open(original)); return compareBodies(model, pairs.map(pair => pair.map(open))); }
function paintThumb(thumb, rules) { const level = {width: thumb.width, height: thumb.height, raw: thumb.raw.subarray(0, Math.ceil(thumb.width / thumb.block) * Math.ceil(thumb.height / thumb.block) * 16)}; paint({materials: [{slots: {_BaseMap: {name: "", block: thumb.block, levels: [level]}}}]}, {rules}); }

const JOBS = {
  decode: ({raw, width, height, block}) => { const pixels = decodeImage(raw, width, height, block, block); return [pixels, [pixels.buffer]]; },
  thumb: ({raw}) => { const {width, height, block, raw: data} = thumbOf(new Bundle(raw)); const pixels = decodeImage(data, width, height, block, block); return [{pixels, width, height}, [pixels.buffer]]; },
  compare: data => { const found = compare(data); return [found, found ? [found.moves.buffer] : []]; },
  build: (data, progress) => { const objects = build(data, progress); return [objects, objects.map(([, raw]) => raw.buffer)]; },
  convert: ({files, platform}) => { const objects = files.map(([name, raw]) => [name, new Bundle(raw).save(PLATFORM[platform])]); return [objects, objects.map(([, raw]) => raw.buffer)]; },
};
if (typeof self !== "undefined" && "onmessage" in self && typeof document === "undefined") self.onmessage = ({data: {id, job, data}}) => {
  try { const [value, move] = JOBS[job](data, share => self.postMessage({id, share})); self.postMessage({id, value}, move); }
  catch (error) { self.postMessage({id, error: String(error?.message ?? error)}); } };
export {pictures};
