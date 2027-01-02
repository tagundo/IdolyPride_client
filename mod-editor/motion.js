// SPDX-License-Identifier: AGPL-3.0-or-later
// Movement in the 3D view: the game's own motions on the bones of a character, the small helper bones of an outfit,
// and the parts that swing (skirts, ribbons, hair).
//
// The motions are read from the installed game files; nothing of them is part of this project. Unity stores such a
// motion as "muscles": how far each joint is bent between its two limits. Quaternions are [x, y, z, w] here.

const RADIAN = Math.PI / 180, STEP = 1 / 60, X = [1, 0, 0], Y = [0, 1, 0], Z = [0, 0, 1];
const times = (a, b) => [a[3] * b[0] + a[0] * b[3] + a[1] * b[2] - a[2] * b[1], a[3] * b[1] - a[0] * b[2] + a[1] * b[3] + a[2] * b[0], a[3] * b[2] + a[0] * b[1] - a[1] * b[0] + a[2] * b[3], a[3] * b[3] - a[0] * b[0] - a[1] * b[1] - a[2] * b[2]];
const back = q => [-q[0], -q[1], -q[2], q[3]];
const turned = (q, v) => { const x = 2 * (q[1] * v[2] - q[2] * v[1]), y = 2 * (q[2] * v[0] - q[0] * v[2]), z = 2 * (q[0] * v[1] - q[1] * v[0]); return [v[0] + q[3] * x + q[1] * z - q[2] * y, v[1] + q[3] * y + q[2] * x - q[0] * z, v[2] + q[3] * z + q[0] * y - q[1] * x]; };
const plus = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]], minus = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], scaled = (a, k) => [a[0] * k, a[1] * k, a[2] * k], dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const unit = q => { const size = Math.hypot(...q) || 1; return q.map(v => v / size); };
/** The turn about ``v`` by its length, in radians. */
const about = v => { const size = Math.hypot(...v); if (size < 1e-9) return [0, 0, 0, 1]; const s = Math.sin(size / 2) / size; return [v[0] * s, v[1] * s, v[2] * s, Math.cos(size / 2)]; };
const limited = (value, low, high) => Math.min(high, Math.max(low, value));
const mix = (a, b, share) => { const sign = a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3] < 0 ? -1 : 1; return unit(a.map((v, i) => v + (b[i] * sign - v) * share)); };
const q4 = q => [q.x, q.y, q.z, q.w], v3 = v => [v.x, v.y, v.z];

// ---- Motions ----

/** One motion file: a clip for the body and one for the face. */
export class Motion {
  constructor(bundle) {
    const assets = bundle.assets[0]; for (const object of assets.objects.filter(row => row.type === "AnimationClip")) { const clip = assets.read(object), curves = readCurves(clip), rows = []; let at = 0;
      for (const row of clip.m_ClipBindingConstant.genericBindings) { rows.push({at, kind: row.typeID, attribute: row.attribute, custom: row.customType}); at += row.typeID === 4 ? row.attribute === 2 ? 4 : 3 : 1; }
      const muscles = rows.filter(row => row.kind === 95 && row.attribute < 137); if (muscles.length) this.body = {curves, rows: muscles}; else this.face = {curves, rows: rows.filter(row => row.kind === 137)};
      this.length = Math.max(this.length ?? 0, clip.m_MuscleClip.m_StopTime); }
    if (!this.body) throw new Error("motion_unsupported");
  }
  /** The muscles at a time, by Unity's own numbers. */
  muscles(time) { const values = this.body.curves(time), out = new Float64Array(137); for (const {at, attribute} of this.body.rows) out[attribute] = values[at]; return out; }
  /** The shapes of the face at a time: hash of the shape's name to its strength in percent. */
  shapes(time) { const out = new Map(); if (this.face) { const values = this.face.curves(time); for (const {at, attribute} of this.face.rows) if (values[at] > .01) out.set(attribute, values[at]); } return out; }
}

/** All curves of a clip as one function of time: first the curves of keys, then the sampled ones, then the constants. */
function readCurves(clip) {
  const {m_StreamedClip: keyed, m_DenseClip: dense, m_ConstantClip: {data: fixed}} = clip.m_MuscleClip.m_Clip.data, words = Uint32Array.from(keyed.data), floats = new Float32Array(words.buffer), curves = Array.from({length: keyed.curveCount}, () => []);
  for (let i = 0; i < words.length;) { const time = floats[i], count = words[i + 1]; i += 2; for (let k = 0; k < count; k++, i += 5) curves[words[i]].push([time, floats[i + 1], floats[i + 2], floats[i + 3], floats[i + 4]]); }
  const many = dense.m_CurveCount, samples = dense.m_SampleArray, places = new Int32Array(curves.length);
  return time => { const out = new Float64Array(curves.length + many + fixed.length); let n = 0;
    curves.forEach((keys, c) => { let at = places[c]; if (keys[at]?.[0] > time) at = 0; while (at + 1 < keys.length && keys[at + 1][0] <= time) at++; places[c] = at; const [start, a, b, d, e] = keys[at] ?? [0, 0, 0, 0, 0], x = Number.isFinite(start) ? time - start : 0; out[n++] = ((a * x + b) * x + d) * x + e; });
    if (many) { const place = limited((time - dense.m_BeginTime) * dense.m_SampleRate, 0, dense.m_FrameCount - 1), low = Math.floor(place), high = Math.min(low + 1, dense.m_FrameCount - 1); for (let i = 0; i < many; i++) out[n++] = samples[low * many + i] * (1 - place + low) + samples[high * many + i] * (place - low); }
    for (const value of fixed) out[n++] = value; return out; };
}

// ---- Muscles to bones ----
//
// Every joint turns from a middle position by a swing (two muscles) and a twist about the bone (a third one). ``rest``
// holds the same angles for the T-pose of the files; they follow from the motions, whose feet and hands are also
// stored as places: with these numbers the calculated ones agree within a degree.

/** ``swing``: [muscle, lowest, highest, axis, angle at rest]; ``twist``: [muscle, lowest, highest, axis]. */
const JOINTS = [
  ["Spine", null, [[0, -40, 40, [-1, 0, 0], 0], [1, -40, 40, [0, 0, -1], 0]], [2, -40, 40, Y]], ["Spine1", "Spine", [[3, -40, 40, [-1, 0, 0], 2], [4, -40, 40, [0, 0, -1], 0]], [5, -40, 40, Y]], ["Spine2", "Spine1", [[6, -20, 20, [-1, 0, 0], -5], [7, -20, 20, [0, 0, -1], 0]], [8, -20, 20, Y]],
  ["Neck", "Spine2", [[9, -40, 40, [-1, 0, 0], 0], [10, -40, 40, [0, 0, -1], 0]], [11, -40, 40, Y]], ["Head", "Neck", [[12, -40, 40, [-1, 0, 0], 0], [13, -40, 40, [0, 0, -1], 0]], [14, -40, 40, Y]]];
[["Left", -1, 15, 21, 37, 55], ["Right", 1, 17, 29, 46, 75]].forEach(([side, s, eye, leg, arm, hand]) => {
  const up = [0, 0, s], front = [0, s, 0], out = [s, 0, 0], down = [0, -1, 0];
  JOINTS.push([side + "Eye", "Head", [[eye, -10, 15, [-1, 0, 0], 0], [eye + 1, -20, 20, front, 0]], null],
    [side + "UpLeg", null, [[leg, -90, 50, X, 26], [leg + 1, -60, 60, up, 0]], [leg + 2, -60, 60, scaled(down, -s)]], [side + "Leg", side + "UpLeg", [[leg + 3, -80, 80, [-1, 0, 0], 83]], [leg + 4, -90, 90, scaled(down, -s)]],
    [side + "Foot", side + "Leg", [[leg + 5, -50, 50, X, 2.9], [leg + 6, -30, 30, up, 0]], null], [side + "ToeBase", side + "Foot", [[leg + 7, -50, 50, X, 0]], null],
    [side + "Shoulder", "Spine2", [[arm, -15, 30, up, 0], [arm + 1, -15, 15, front, 0]], null], [side + "Arm", side + "Shoulder", [[arm + 2, -60, 100, up, 38.7], [arm + 3, -100, 100, front, 29.5]], [arm + 4, -90, 90, scaled(out, -s)]],
    [side + "ForeArm", side + "Arm", [[arm + 5, -80, 80, front, 79.5]], [arm + 6, -90, 90, scaled(out, -s)]], [side + "Hand", side + "ForeArm", [[arm + 7, -80, 80, up, 0], [arm + 8, -40, 40, front, 0]], null]);
  // Fingers bend about their own axes: the third one to stretch, the second one to spread.
  ["Thumb", "Index", "Middle", "Ring", "Pinky"].forEach((name, i) => { const at = hand + i * 4, bone = `${side}Hand${name}`, aside = i > 2 ? [0, -1, 0] : Y, straight = [0, 0, -1], [wide, apart, first, next] = [[25, 12, -38, 22.6], [20, -14, 33, 36.5], [7.5, -5, 33, 36.5], [7.5, -8, 33, 36.5], [20, -16, 33, 36.5]][i];
    JOINTS.push([bone + 1, side + "Hand", [[at, ...(i ? [-50, 50] : [-20, 20]), straight, first], [at + 1, -wide, wide, aside, apart]], null, true]); for (const k of [2, 3]) JOINTS.push([bone + k, bone + (k - 1), [[at + k, ...(i ? [-45, 45] : [-40, 35]), straight, next]], null, true]); });
});
const FEET = [["Left", 14], ["Right", 21]], FOOT = [-.5, .5, -.5, .5]; // Where the places of the feet start in a motion, and the axes they are written in.
const bent = (value, low, high) => (value >= 0 ? value * high : -value * low) * RADIAN;
const together = (rows, angle) => rows.reduce((sum, row) => plus(sum, scaled(row[3], angle(row))), [0, 0, 0]);

/** The bones of a whole character: the body, and the hair and the face on its head. */
export class Actor {
  constructor(parts) { // [name, model] with the body first.
    this.nodes = []; this.named = new Map(); this.parts = new Map(); const ids = this.ids = new Map(), head = parts[0][1].byName.get("Head");
    for (const [name, model] of parts) { const own = []; this.parts.set(name, {model, own});
      const add = bone => { const key = name + bone.id; if (ids.has(key)) return ids.get(key); const above = model.bones.get(bone.parent), parent = above ? add(above) : name === parts[0][0] ? null : ids.get(parts[0][0] + head?.id) ?? null;
        const node = {name: bone.name, bone, parent, part: name, depth: parent ? parent.depth + 1 : 0}; ids.set(key, node); this.nodes.push(node); own.push(node); if (!this.named.has(bone.name)) this.named.set(bone.name, node); return node; };
      for (const bone of model.bones.values()) add(bone); }
    this.renew();
  }

  /** Takes the present bones of the models, after an edit as well. */
  renew() {
    for (const node of this.nodes) { const {p, q, s} = node.bone; node.p0 = v3(p); node.q0 = q4(q); node.p = node.p0; node.q = node.q0; node.s = v3(s); } this.#places();
    this.rest = new Map(this.nodes.map(node => [node, node.turn])); this.joints = JOINTS.filter(([name]) => this.named.has(name)).map(([name, above, swing, twist, own]) => { const node = this.named.get(name), to = this.rest.get(node);
      const axes = swing.map(row => own ? [...row.slice(0, 3), turned(to, row[3]), row[4]] : row); return {node, above: this.named.get(above), swing: axes, twist, still: back(about(together(axes, row => row[4] * RADIAN)))}; });
    this.hips = this.named.get("Hips"); this.feet = FEET.map(([side, at]) => ({at, node: this.named.get(side + "Foot"), way: [side + "UpLeg", side + "Leg", side + "Foot"].map(name => this.named.get(name))}));
    this.stature = this.hips ? this.hips.place[1] : 1; this.helpers = helpers(this); this.sway = new Sway(this, this.sway);
  }

  #places(from = this.nodes) { for (const node of from) { const {parent, p, q} = node; if (!parent) { node.turn = q; node.place = p; } else { node.turn = times(parent.turn, q); node.place = plus(parent.place, turned(parent.turn, [p[0] * parent.s[0], p[1] * parent.s[1], p[2] * parent.s[2]])); } } }

  still() { for (const node of this.nodes) { node.p = node.p0; node.q = node.q0; } }

  /** Standing straight with both arms ``angle`` radians below the level. */
  hang(angle) { this.still(); this.#places(); for (const side of ["Left", "Right"]) { const arm = this.named.get(side + "Arm"), next = this.named.get(side + "ForeArm"); if (!arm?.parent || !next) continue; const way = next.place[0] < arm.place[0] ? 1 : -1; arm.q = times(back(arm.parent.turn), times(about([0, 0, way * angle]), arm.turn)); } this.#places(); }

  /** Puts the bones where the muscles say. The hips follow from the places of both feet. */
  pose(m) {
    this.still(); const way = new Map(); let hold;
    const bend = joint => { const {swing, twist, still} = joint, turn = times(still, about(together(swing, ([muscle, low, high]) => bent(m[42 + muscle], low, high)))); return twist ? times(turn, about(scaled(twist[3], bent(m[42 + twist[0]], twist[1], twist[2])))) : turn; };
    // ``way`` holds how far a bone has turned from its rest, seen from the hips.
    for (const joint of this.joints) way.set(joint.node, times((joint.above && way.get(joint.above)) || [0, 0, 0, 1], bend(joint)));
    const root = unit([m[10], m[11], m[12], m[13]]), scale = this.stature, seat = [], at = [];
    for (const foot of this.feet) { if (!foot.node) continue; const [thigh, shin, ankle] = foot.way, goal = unit([m[foot.at + 3], m[foot.at + 4], m[foot.at + 5], m[foot.at + 6]]), turn = times(times(root, goal), back(FOOT)), hips = times(turn, back(way.get(ankle)));
      const place = [thigh, shin, ankle].reduce((sum, node, i, all) => plus(sum, turned(i ? way.get(all[i - 1]) : [0, 0, 0, 1], minus(restPlace(node), i ? restPlace(all[i - 1]) : restPlace(this.hips)))), [0, 0, 0]);
      const floor = scaled(plus([m[7], m[8], m[9]], turned(root, [m[foot.at], m[foot.at + 1], m[foot.at + 2]])), scale); seat.push(hips); at.push({ankle: plus(floor, turned(turn, [0, restPlace(ankle)[1], 0])), place}); }
    if (seat.length === 2) hold = {turn: mix(seat[0], seat[1], .5)}; else hold = {turn: root}; const middle = at.map(row => minus(row.ankle, turned(hold.turn, row.place))); hold.place = middle.length ? scaled(middle.reduce(plus), 1 / middle.length) : restPlace(this.hips);
    this.#places(); const set = (node, turn) => { node.q = times(back(node.parent?.turn ?? [0, 0, 0, 1]), turn); node.turn = turn; };
    for (const node of this.nodes) { if (node === this.hips) { set(node, times(hold.turn, this.rest.get(node))); node.p = turned(back(node.parent?.turn ?? [0, 0, 0, 1]), minus(hold.place, node.parent?.place ?? [0, 0, 0])); node.place = hold.place; continue; }
      if (way.has(node)) { this.#places([node]); set(node, times(times(hold.turn, way.get(node)), this.rest.get(node))); } else this.#places([node]); }
  }

  /** After ``pose`` or ``still``: the helper bones and, for ``steps`` sixtieths of a second, the swinging parts. */
  finish(steps) { for (const helper of this.helpers) helper(); this.#places(); if (steps) { for (let i = 0; i < steps; i++) this.sway.step(); } this.sway.apply(); this.#places(); }

  /** After a jump to another place or time: the swinging parts begin anew instead of flying there. */
  jump() { this.sway.fresh = true; }

  /** Where a bone points to and where its top is. */
  facing(name) { const node = this.named.get(name); return node && [turned(node.turn, Z), turned(node.turn, Y)]; }

  /** The matrices of a mesh of ``part``: from the mesh as it was made to the present bones. */
  matrices(part, mesh) {
    const out = mesh.matrices ??= new Float32Array(mesh.bind.length * 16); mesh.bind.forEach((b, i) => { const node = this.ids.get(part + mesh.bones[i]); if (!node) { out.set([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], i * 16); return; }
      const [x, y, z, w] = node.turn, s = node.s, p = node.place, m = [(1 - 2 * (y * y + z * z)) * s[0], 2 * (x * y + z * w) * s[0], 2 * (x * z - y * w) * s[0], 2 * (x * y - z * w) * s[1], (1 - 2 * (x * x + z * z)) * s[1], 2 * (y * z + x * w) * s[1], 2 * (x * z + y * w) * s[2], 2 * (y * z - x * w) * s[2], (1 - 2 * (x * x + y * y)) * s[2]];
      for (let c = 0; c < 4; c++) { for (let r = 0; r < 3; r++) out[i * 16 + c * 4 + r] = m[r] * b[c * 4] + m[3 + r] * b[c * 4 + 1] + m[6 + r] * b[c * 4 + 2] + (c === 3 ? p[r] : 0); out[i * 16 + c * 4 + 3] = c === 3 ? 1 : 0; } }); return out;
  }
}
const REST = new WeakMap(), restPlace = node => { let place = REST.get(node.bone); if (!place || place.p !== node.p0) { const above = node.parent; let at = node.p0; for (let up = above; up; up = up.parent) at = plus(up.p0, turned(up.q0, at)); REST.set(node.bone, place = {p: node.p0, at}); } return place.at; };

// ---- Helper bones ----

/** Angles about x, y and z for the six orders of Unity's mathematics (0: x first, then y, then z), and back. */
const ORDERS = [[0, 1, 2], [0, 2, 1], [1, 0, 2], [1, 2, 0], [2, 0, 1], [2, 1, 0]], AXES = [X, Y, Z];
export function fromAngles(angles, order) { return ORDERS[order].reduce((q, axis) => times(about(scaled(AXES[axis], angles[axis] * RADIAN)), q), [0, 0, 0, 1]); }
export function toAngles(q, order) {
  const [a, b, c] = ORDERS[order], even = (b - a + 3) % 3 === 1 ? 1 : -1, m = AXES.map(axis => turned(q, axis)), out = [0, 0, 0]; // m[column][row]
  out[a] = Math.atan2(even * m[b][c], m[c][c]); out[b] = Math.asin(limited(-even * m[a][c], -1, 1)); out[c] = Math.atan2(even * m[a][b], m[a][a]); return out.map(v => v / RADIAN);
}

/** Small bones that follow a joint by a share of its angles: they keep the volume of an elbow and lift a skirt off the leg. */
function helpers(actor) {
  const out = []; for (const [part, {model}] of actor.parts) for (const {kind, bone, value: v} of model.scripts) { if (kind !== "VLActorExpressionBone" || v._lispText || !v.m_Enabled) continue;
    const node = actor.nodes.find(row => row.part === part && row.name === bone), source = actor.ids.get(part + v._referenceBone.m_PathID) ?? actor.named.get(v._referenceActorBoneName); if (!node || !source || v._transformType > 1) continue;
    const rows = v._useAxisMask ? v._axisData : [0, 1, 2].map(() => ({coefficient: v._coefficient, min: v._min, max: v._max})), from = [0, 1, 2]; if (v._useAxisMask && v._axisData.length === 3) v._axisData.forEach((row, i) => { from[row.outputAxisType] = i; }); else if (v._useCustomOutput) from[v._outputAxisType] = v._axisType;
    const mask = v._useAxisMask ? v._axisMask : 1 << (v._useCustomOutput ? v._outputAxisType : v._axisType), order = v._rotationOrder, place = (v._useCustomOutput ? v._outputTransformType : v._transformType) === 0;
    out.push(() => { const seen = v._transformType === 0 ? source.p : toAngles(times(back(source.q0), source.q), order), next = seen.map((angle, i) => limited(angle * rows[i].coefficient, rows[i].min, rows[i].max));
      const now = place ? node.p : toAngles(times(back(node.q0), node.q), order), result = now.map((old, axis) => mask >> from[axis] & 1 ? next[from[axis]] : old); if (place) node.p = result; else node.q = times(node.q0, fromAngles(result, order)); }); }
  return out;
}

// ---- Swinging parts ----
//
// The rules of the game, step by step: the end of each bone is drawn back to its place, keeps a part of its speed,
// is pushed out of the simple bodies around the character, and the bone turns after it within its limits.

const PULL = 40 * STEP, FALL = -.01, NEAR = 1e-10;
/** The shortest turn from one direction to another. */
function between(a, b) {
  const p = Math.hypot(...a), q = Math.hypot(...b); if (p < 1e-19 || q < 1e-19) return [0, 0, 0, 1]; const c = dot(a, b) / p / q; if (c >= 1) return [0, 0, 0, 1];
  let axis = [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]; if (c <= -1) { axis = [0, a[2], -a[1]]; if (dot(axis, axis) < 1e-10) axis = [-a[2], 0, a[0]]; }
  const size = Math.hypot(...axis); if (size < 1e-19) return [0, 0, 0, 1]; return about(scaled(axis, Math.acos(limited(c, -1, 1)) / size));
}
/** Keeps ``to`` at ``length`` from ``from``. */
const reach = (from, to, length) => { const d = minus(to, from), size = dot(d, d); return size > NEAR ? plus(from, scaled(d, length / Math.sqrt(size))) : to; };
/** The closest points of two lines with ends, as shares of each. */
function closest(p, q, r, s) {
  const u = minus(q, p), v = minus(s, r), w = minus(p, r), a = dot(u, u), e = dot(v, v), f = dot(v, w), tiny = 1e-5; if (a <= tiny && e <= tiny) return [0, 0]; if (a <= tiny) return [0, limited(f / e, 0, 1)]; const c = dot(u, w); if (e <= tiny) return [limited(-c / a, 0, 1), 0];
  const b = dot(u, v), d = a * e - b * b; const first = d > tiny ? limited((b * f - c * e) / d, 0, 1) : 0, second = (b * first + f) / e; return second < 0 ? [limited(-c / a, 0, 1), 0] : second > 1 ? [limited((b - c) / a, 0, 1), 1] : [first, second];
}
/** Where a ball or a rounded line has to go to leave a body: [the way out, the point it is measured from, the distance]. */
function push(mover, body) {
  if (!(mover.mask & body.mask) || mover.type === 4 || body.type === 4) return null; // The fourth kind touches nothing.
  if (body.type === 3) { const deep = dot(mover.a, body.b) - body.r1; return mover.type || deep > mover.r1 ? null : [body.b, mover.a, mover.r1 - deep]; } // A plane.
  const ball = mover.type === 0, round = body.type === 0, [s, t] = closest(mover.a, ball ? mover.a : mover.b, body.a, round ? body.a : body.b), at = plus(body.a, scaled(minus(round ? body.a : body.b, body.a), t));
  const d = minus(plus(mover.a, scaled(minus(ball ? mover.a : mover.b, mover.a), s)), at), size = dot(d, d), room = (ball ? mover.r1 : mover.r1 * (1 - s) + mover.r2 * s) + (round ? body.r1 : body.r1 * (1 - t) + body.r2 * t); if (size > room * room) return null;
  const long = Math.sqrt(size); return [long > 1e-5 ? scaled(d, 1 / long) : [0, 0, 0], at, room];
}
/** A line between two joints; it may begin and end a little inside them. */
function line(at, end, gap) {
  const d = minus(end, at), long = Math.hypot(...d), sum = gap[0] + gap[1]; if (!(gap[0] > 0 || gap[1] > 0) || long <= .01) return [at, end]; let [first, last] = gap;
  if (long < sum) { const over = sum - long; first = Math.max(0, first - first * over / sum); last = Math.max(0, last - last * over / (last + first)); } return [plus(at, scaled(d, first / long)), minus(end, scaled(d, last / long))];
}
const shapeOf = c => { const centre = v3(c.vector3_A), out = {type: c.type, mask: c.collisionMask, r1: c.float_A, r2: c.float_B, a0: centre, b0: centre}; if (c.type === 1) { const half = scaled(AXES[c.vector3_B.x] ?? X, c.vector3_B.y / 2 - c.float_A); out.a0 = minus(centre, half); out.b0 = plus(centre, half); } return out; };

class Sway {
  constructor(actor, before) {
    const rows = [], byNode = new Map(), nodes = new Map(actor.nodes.map(node => [node.part + ":" + node.name, node])), nodeOf = (part, name) => nodes.get(part + ":" + name); this.bodies = []; this.chains = [];
    const add = (node, v, body) => { const row = {node, v, body, local: node.p0, long: Math.hypot(...node.p0), speed: [0, 0, 0]}; row.axis = scaled(row.local, 1 / (row.long || 1)); rows.push(row); byNode.set(node, row); }, chains = [];
    for (const [part, {model}] of actor.parts) for (const script of model.scripts) { const {kind, bone} = script, v = model.swayOf ? model.swayOf(script) : script.value, node = v.m_Enabled && nodeOf(part, bone); if (!node) continue;
      if (kind === "ActorSwingDynamicBone") add(node, v, shapeOf(v.dynamicCollider));
      if (kind === "ActorSwingStaticBone") this.bodies.push({node, ...shapeOf(v.staticCollider)});
      if (kind === "ActorSwingChain") chains.push([part, model, v]);
      if (kind === "ActorSwingBreastBone") for (const side of ["left", "right"]) { // Like a swinging bone with its end, a little like the game, which also keeps the arms out.
        const [at, end] = [side + "Breast", side + "BreastEnd"].map(key => nodeOf(part, model.bones.get(v[key]?.m_PathID)?.name)), none = {type: 0, mask: 0, r1: 0, r2: 0, a0: [0, 0, 0], b0: [0, 0, 0]}; if (!at || !end || end.parent !== at || byNode.has(at)) continue;
        add(at, {limitInfo: v.limitInfo}, none); add(end, {damping: v.damping, stiffness: v.stiffness, spring: v.spring, mass: 0, limitInfo: {useLimit: 0}}, none); } }
    rows.sort((a, b) => a.node.depth - b.node.depth); this.rows = rows; for (const row of rows) { row.above = byNode.get(row.node.parent) ?? null; if (row.above && !row.above.next) row.above.next = row; const id = row.v.referenceLimitInfo?.bone.m_PathID, model = actor.parts.get(row.node.part).model; row.guide = id ? byNode.get(nodeOf(row.node.part, model.owners.get(id))) : null; }
    for (const [part, model, v] of chains) for (const layer of v.chains.layers) if (layer.active) { const list = layer.bones.map(row => byNode.get(nodeOf(part, model.owners.get(row.m_PathID)))); // Neighbours keep a rounded line between them.
      for (let i = 0; i + 1 < list.length; i++) if (list[i] && list[i + 1]) this.chains.push({a: list[i], b: list[i + 1], depth: list[0]?.node.depth, type: 2, r1: layer.radius, r2: layer.radius, mask: list[i].body.mask | list[i + 1].body.mask}); }
    this.fresh = true; if (before) for (const row of rows) { const old = before.rows.find(item => item.node === row.node); if (old?.place) { Object.assign(row, {place: old.place, speed: old.speed}); this.fresh = false; } } // An edit goes on from the present swing.
  }

  /** Bones as their parents hold them, without a swing. */
  #settle() { for (const row of this.rows) { const up = row.above ?? row.node.parent; row.turn = times(up.turn, row.node.q0); row.place = plus(up.place, turned(up.turn, row.local)); row.speed = [0, 0, 0]; } }
  step() {
    const {rows} = this; if (!rows.length) return; if (this.fresh) { this.fresh = false; this.#settle(); for (let i = 0; i < 30; i++) this.step(); }
    for (const body of this.bodies) { const {node} = body; if (body.type === 2) [body.a, body.b] = line(node.place, node.parent?.place ?? node.place, body.a0); else { body.a = plus(node.place, turned(node.turn, body.a0)); body.b = body.type === 3 ? turned(node.turn, Y) : plus(node.place, turned(node.turn, body.b0)); } }
    for (let first = 0; first < rows.length;) { let last = first; const depth = rows[first].node.depth; while (last < rows.length && rows[last].node.depth === depth) last++;
      for (let i = first; i < last; i++) this.#move(rows[i]); for (const chain of this.chains) if (chain.depth === depth + 1) this.#part(chain); for (let i = first; i < last; i++) this.#turn(rows[i]); first = last; }
  }
  #move(row) {
    const {node, above} = row, up = above ?? node.parent; row.base = row.turn = times(up.turn, node.q0); if (!above) row.place = plus(up.place, turned(up.turn, row.local)); // The parent has turned already.
    const end = row.next; if (!end) return; const {damping, stiffness, spring, mass} = end.v, from = row.place, want = plus(from, turned(row.base, end.local)), pull = (1 - damping) ** 2, ahead = turned(row.base, end.axis), old = end.place;
    const speed = [0, 1, 2].map(i => PULL * (spring * end.speed[i] + pull * (want[i] - old[i]) + stiffness * ahead[i] + (i === 1 ? mass * FALL : 0))); end.speed = speed; let place = plus(old, speed);
    row.turn = times(between(ahead, minus(place, from)), row.base); place = reach(from, place, end.long); const ball = {...end.body}; const put = () => { if (ball.type === 2) [ball.a, ball.b] = line(place, from, ball.a0); else { ball.a = plus(place, turned(row.turn, ball.a0)); ball.b = plus(place, turned(row.turn, ball.b0)); } }; put();
    for (const body of this.bodies) { const hit = push(ball, body); if (hit) { place = reach(from, plus(hit[1], scaled(hit[0], hit[2])), end.long); put(); } } end.place = place;
  }
  #part(chain) {
    const {a, b} = chain; if (!a.above || !b.above) return; for (const body of this.bodies) { const line = {type: 2, mask: chain.mask, r1: chain.r1, r2: chain.r2, a: a.place, b: b.place}, hit = push(line, body); if (!hit) continue;
      const d = minus(b.place, a.place), size = Math.hypot(...d) || 1, along = scaled(d, 1 / size), to = plus(hit[1], scaled(hit[0], hit[2])), by = minus(to, plus(a.place, scaled(along, dot(along, minus(to, a.place))))); a.place = reach(a.above.place, plus(a.place, by), a.long); b.place = reach(b.above.place, plus(b.place, by), b.long); }
  }
  #turn(row) {
    const end = row.next; if (!end) return; let turn = times(between(turned(row.turn, end.axis), minus(end.place, row.place)), row.turn); const {limitInfo: limit, referenceLimitInfo: other} = row.v;
    if (limit.useLimit) { const angles = toAngles(times(back(row.base), turn), 4), held = [limit.axisX, limit.axisY, limit.axisZ].map((range, i) => limited(angles[i], range.x, range.y)); turn = times(row.base, fromAngles(held, 4)); }
    if (row.guide) { const own = toAngles(turn, 4), its = toAngles(row.guide.turn, 4); ["x", "y", "z"].forEach((axis, i) => { if (other.max[axis]) own[i] = Math.min(own[i], its[i]); if (other.min[axis]) own[i] = Math.max(own[i], its[i]); }); turn = fromAngles(own, 4); }
    row.turn = unit(turn); end.place = plus(row.place, turned(row.turn, end.local));
  }
  apply() { for (const row of this.rows) if (row.turn) { const up = row.above?.turn ?? row.node.parent.turn; row.node.q = row.next ? times(back(up), row.turn) : row.node.q0; } }
}
