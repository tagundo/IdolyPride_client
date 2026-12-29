// SPDX-License-Identifier: AGPL-3.0-or-later
// The size of a part, on its own bones. A bone carries everything under it, so a larger Head takes the hat with it,
// a larger LeftHand its glove and its fingers, a larger LeftFoot its shoe. The game reads the sizes from the file,
// so a mod keeps them; the swing of what hangs under a bone is worked out on the moved bones as usual.
const SIDES = ["Left", "Right"], FINGERS = ["Thumb", "Index", "Middle", "Ring", "Pinky"];
const both = name => SIDES.map(side => side + name);

/** What the sliders of the page reach: a tenth of the size up to three times it. ``resize`` itself takes any number above -1. */
export const SIZE = [-.9, 2];
/** The parts the page offers by name; anything else is sized by the name of its bone. */
export const GROUPS = {
  head: ["Head"], hand: both("Hand"), foot: both("Foot"),
  finger: FINGERS.flatMap(finger => both(`Hand${finger}1`)), toe: both("ToeBase"), arm: both("ForeArm"), leg: both("Leg"),
};
/** The bones that a mesh of this model hangs on, by their id. A bone no mesh uses moves nothing. */
function skinned(model) {
  if (model.skinnedBones) return model.skinnedBones;
  const out = new Set();
  for (const mesh of model.meshes) { const {joints, weights, bones} = mesh; if (!joints) continue;
    for (let i = 0; i < joints.length; i++) if (!weights || weights[i] > .001) out.add(bones[joints[i]]); }
  return model.skinnedBones = out;
}
/** Every bone that carries a part of the model: one a mesh hangs on, and all the bones above it, which take it along when they grow. */
function carrying(model) {
  if (model.carryingBones) return model.carryingBones;
  const out = new Set();
  for (const id of skinned(model)) { let at = model.bones.get(id), depth = 0; while (at && !out.has(at.id) && depth++ < 128) { out.add(at.id); at = model.bones.get(at.parent); } }
  return model.carryingBones = out;
}
/** Whether this bone, or anything under it, carries a part of the model: only then does its size change what is seen. */
export const carries = (model, name) => { const bone = model.byName.get(name); return !!bone && carrying(model).has(bone.id); };
/** The bones that can be sized one by one: not the object of the file itself, not the holders of the meshes, and nothing that moves nothing. */
export const ownBones = model => [...model.bones.values()].filter(bone => bone.name && !/^Geo_|^mdl_chr_/.test(bone.name) && carries(model, bone.name)).map(bone => bone.name);
export const bonesOf = (model, key) => (GROUPS[key] ?? [key]).filter(name => model.byName.has(name));
/** Whether a model has anything to size under this name. */
export const hasGroup = (model, key) => bonesOf(model, key).some(name => carries(model, name));

/** ``sizes``: {head: .2, LeftHandThumb1: -.1} for a head a fifth larger and thumbs a tenth smaller.
 *  It runs after ``shape``, which puts every bone back as the file has it, and before ``commit``. */
export function resize(model, sizes) {
  for (const [key, value] of Object.entries(sizes ?? {})) {
    const by = 1 + Math.max(-.99, Number(value) || 0); if (by === 1) continue; // Nothing turns inside out, and nothing else is held back.
    for (const name of bonesOf(model, key)) { const bone = model.byName.get(name); for (const axis of ["x", "y", "z"]) bone.s[axis] *= by; }
  }
}
