// SPDX-License-Identifier: AGPL-3.0-or-later
// Moving the points of a model by hand, and changing how far they follow a bone. A recipe keeps only the points that differ from
// the file: ``mesh`` is {number of a mesh: {n: how many points it had, move: text, hold: text}}. The points move before every other
// edit, so measures and lengths work on the new form.

const STEP = 5e-5, SPOT = 1e-5, TWIN = 3e-3, LEAST = 1 / 512; // Metres of one step; points this near are one; how far off the other side may be; a weight below this is none.
const MOST = 4; // Bones of a point.

// ---- As text: the gap to the last changed point, then its numbers. ----
class Out { constructor() { this.list = []; } byte(v) { this.list.push(v & 255); } count(v) { while (v > 127) { this.byte(v | 128); v >>>= 7; } this.byte(v); } short(v) { this.byte(v); this.byte(v >> 8); }
  text() { let text = ""; for (let i = 0; i < this.list.length; i += 4096) text += String.fromCharCode(...this.list.slice(i, i + 4096)); return btoa(text); } }
class In { constructor(text) { let raw = ""; try { raw = atob(text); } catch { /* Nothing is kept then. */ } this.raw = raw; this.at = 0; } get done() { return this.at >= this.raw.length; } byte() { return this.raw.charCodeAt(this.at++) || 0; } count() { let v = 0, shift = 0, byte; do { byte = this.byte(); v |= (byte & 127) << shift; shift += 7; } while (byte > 127 && shift < 32); return v; } short() { const v = this.byte() | this.byte() << 8; return v; } }
/** Movements of points, three numbers each, as text; null when nothing moves. */
export function movesText(moves) { const out = new Out(); let last = 0; for (let i = 0; i < moves.length / 3; i++) { const q = [0, 1, 2].map(k => Math.max(-32767, Math.min(32767, Math.round(moves[i * 3 + k] / STEP)))); if (!q.some(Boolean)) continue; out.count(i - last); last = i; q.forEach(v => out.short(v)); } return out.list.length ? out.text() : null; }
export function movesOf(text, count) { const out = new Float32Array(count * 3); if (!text) return out; const from = new In(text); let i = 0; while (!from.done) { i += from.count(); for (let k = 0; k < 3; k++) { const v = from.short() << 16 >> 16; if (i < count) out[i * 3 + k] = v * STEP; } } return out; }
/** The bones of the points that differ from ``plain``; null when none does. */
export function holdText({weights, joints}, plain) {
  const out = new Out(); let last = 0; for (let i = 0; i < weights.length / 4; i++) { let same = true; for (let k = i * 4; k < i * 4 + 4; k++) if (Math.abs(weights[k] - plain.weights[k]) > 1e-4 || weights[k] && joints[k] !== plain.joints[k]) same = false; if (same) continue; out.count(i - last); last = i; const own = [0, 1, 2, 3].map(k => i * 4 + k).filter(k => weights[k] > 0); out.byte(own.length); for (const k of own) { out.count(joints[k]); out.short(Math.round(weights[k] * 65535)); } }
  return out.list.length ? out.text() : null;
}
export function holdOf(text, plain) { const weights = plain.weights.slice(), joints = plain.joints.slice(), from = new In(text ?? ""), count = weights.length / 4; let i = 0; while (!from.done) { i += from.count(); const list = Array.from({length: Math.min(MOST, from.byte())}, () => [from.count(), from.short() / 65535]), sum = list.reduce((all, row) => all + row[1], 0); if (i < count && sum > 0) for (let k = 0; k < 4; k++) { joints[i * 4 + k] = list[k]?.[0] ?? 0; weights[i * 4 + k] = (list[k]?.[1] ?? 0) / sum; } } return {weights, joints}; }

/** Whether the numbers of points still mean the same points: parts of other outfits come behind them. */
const fits = (row, mesh, recipe) => row && (row.n === mesh.count || recipe.grafts?.length > 0 && row.n < mesh.count);
const plainOf = mesh => mesh.plain ??= {weights: mesh.weights, joints: mesh.joints};
/** Brings the kept points to a model that was just reset. */
export function sculpted(model, recipe) {
  model.meshes.forEach((mesh, i) => { const row = recipe.mesh?.[i], good = fits(row, mesh, recipe); if (mesh.plain) ({weights: mesh.weights, joints: mesh.joints} = mesh.plain); mesh.held = false; if (!good) return;
    if (row.move) { const moves = movesOf(row.move, mesh.count); for (let k = 0; k < moves.length; k++) mesh.positions[k] += moves[k]; } if (row.hold && mesh.weights) { const top = mesh.bones.length, next = holdOf(row.hold, plainOf(mesh)); if (next.joints.every(j => j < top)) { Object.assign(mesh, next); mesh.held = true; } } });
}
/** ``mesh`` of a recipe after parts of the meshes went away; ``drop(i, n)``: part ``n`` of mesh ``i`` is gone with its points. */
export function withoutPoints(rows, model, drop) {
  const out = {}; for (const [i, row] of Object.entries(rows ?? {})) { const mesh = model.meshes[i], gone = new Uint8Array(mesh.count); (mesh.whole ?? mesh.parts).forEach((list, n) => { if (drop(Number(i), n)) for (const v of list) gone[v] = 1; }); const left = []; for (let v = 0; v < mesh.count; v++) if (!gone[v]) left.push(v);
    const pick = (data, width) => { const list = new Float32Array(left.length * width); left.forEach((v, at) => list.set(data.subarray(v * width, v * width + width), at * width)); return list; }, next = {n: left.length}, move = row.move && movesText(pick(movesOf(row.move, mesh.count), 3)); if (move) next.move = move;
    if (row.hold && mesh.weights) { const plain = plainOf(mesh), all = holdOf(row.hold, plain), part = {weights: pick(all.weights, 4), joints: pick(all.joints, 4)}, hold = holdText(part, {weights: pick(plain.weights, 4), joints: pick(plain.joints, 4)}); if (hold) next.hold = hold; } if (next.move || next.hold) out[i] = next; }
  return Object.keys(out).length ? out : undefined;
}

// ---- What hangs together. Points at one place are one: a seam of the picture or the back of a cloth must not open. ----
/** ``of``: the number of the spot of each point; ``spots``: the points there; ``near``: the spots around each, along the triangles. */
export function netOf(mesh) {
  if (mesh.net) return mesh.net; const points = mesh.original ?? mesh.positions, known = new Map(), of = new Int32Array(mesh.count), spots = [], place = i => `${Math.round(points[i * 3] / SPOT)},${Math.round(points[i * 3 + 1] / SPOT)},${Math.round(points[i * 3 + 2] / SPOT)}`;
  for (let i = 0; i < mesh.count; i++) { const name = place(i); let spot = known.get(name); if (spot === undefined) { known.set(name, spot = spots.length); spots.push([]); } of[i] = spot; spots[spot].push(i); }
  const near = spots.map(() => new Set()); for (const list of mesh.whole ?? mesh.parts) for (let t = 0; t < list.length; t += 3) for (const [a, b] of [[0, 1], [1, 2], [2, 0]]) { const x = of[list[t + a]], y = of[list[t + b]]; if (x !== y) { near[x].add(y); near[y].add(x); } }
  return mesh.net = {of, spots, near: near.map(set => [...set]), sides: null, points};
}
/** The spot on the other half of the body, or -1. */
function across(net, spot) {
  const {points, spots} = net, cell = v => Math.floor(v / TWIN); if (!net.sides) { net.sides = {cells: new Map(), found: new Map()}; spots.forEach(([i], n) => { const name = `${cell(points[i * 3])},${cell(points[i * 3 + 1])},${cell(points[i * 3 + 2])}`, list = net.sides.cells.get(name); if (list) list.push(n); else net.sides.cells.set(name, [n]); }); }
  const {cells, found} = net.sides; if (found.has(spot)) return found.get(spot); const at = spots[spot][0] * 3, p = [-points[at], points[at + 1], points[at + 2]], c = p.map(cell); let best = -1, least = TWIN;
  for (let x = -1; x < 2; x++) for (let y = -1; y < 2; y++) for (let z = -1; z < 2; z++) for (const other of cells.get(`${c[0] + x},${c[1] + y},${c[2] + z}`) ?? []) { const i = spots[other][0] * 3, d = Math.hypot(points[i] - p[0], points[i + 1] - p[1], points[i + 2] - p[2]); if (d < least) { least = d; best = other; } } found.set(spot, best); return best;
}
const otherSide = name => /^Left|_L(_|$)/.test(name) ? name.replace(/^Left/, "Right").replace(/_L(_|$)/, "_R$1") : name.replace(/^Right/, "Left").replace(/_R(_|$)/, "_L$1");

const turned = (m, x, y, z) => [m[0] * x + m[3] * y + m[6] * z, m[1] * x + m[4] * y + m[7] * z, m[2] * x + m[5] * y + m[8] * z];
function inverse(m) { const [a, b, c, d, e, f, g, h, i] = m, A = e * i - f * h, B = f * g - d * i, C = d * h - e * g, det = a * A + b * B + c * C; return Math.abs(det) < 1e-12 ? [1, 0, 0, 0, 1, 0, 0, 0, 1] : [A, c * h - b * i, b * f - c * e, B, a * i - c * g, c * d - a * f, C, b * g - a * h, a * e - b * d].map(v => v / det); }

/** One touch on the model. ``screen`` is what is seen (cut.js ``screenOf``); ``matrices(i)`` gives the bones of mesh ``i`` as the view has them. */
export class Touch {
  /** ``style``: {tool, size: pixels, by: 0 to 1, both, all: also what does not hang together with the place, bone: its name}. */
  constructor(model, recipe, style, screen, layer, matrices) {
    Object.assign(this, {model, recipe, style, screen, layer, matrices}); this.rows = screen.rows.filter(row => row.layer === layer); this.worlds = new Map(this.rows.map(row => [row.mesh, row.points.slice()])); this.moved = new Map(); this.holds = new Map(); const m = screen.matrix, size = (...v) => Math.hypot(...v);
    this.right = [m[0], m[4], m[8]]; this.up = [m[1], m[5], m[9]]; this.wide = size(...this.right); this.high = size(...this.up); this.right = this.right.map(v => v / this.wide); this.up = this.up.map(v => v / this.high); const far = size(m[3], m[7], m[11]); this.away = [m[3] / far, m[7] / far, m[11] / far];
  }
  /** The middle of the brush on the model: {mesh, t, at: place in the world, metres: of one pixel there}, or null beside it. */
  place(x, y, found) {
    const {screen} = this; if (!found || screen.rows[found.row].layer !== this.layer) return null; const row = screen.rows[found.row], p = screen.places[found.row], ids = [0, 1, 2].map(k => row.index[found.t * 3 + k]), [a, b, c] = ids.map(i => [p[i * 3], p[i * 3 + 1], p[i * 3 + 2]]), size = (b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1]);
    let u = ((x - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (y - a[1])) / size, v = ((b[0] - a[0]) * (y - a[1]) - (x - a[0]) * (b[1] - a[1])) / size; u = Math.max(0, Math.min(1, u)); v = Math.max(0, Math.min(1 - u, v)); const shares = [(1 - u - v) / a[2], u / b[2], v / c[2]], sum = shares[0] + shares[1] + shares[2], world = this.worlds.get(row.mesh);
    return {mesh: row.mesh, ids, at: [0, 1, 2].map(r => ids.reduce((all, i, k) => all + world[i * 3 + r] * shares[k] / sum, 0)), metres: 2 / sum / (screen.width * this.wide)};
  }
  /** The spots under the brush: [[number of the mesh, spot, how much]]. */
  #under({mesh, ids, at, metres}) {
    const radius = this.style.size * metres, out = [], take = (i, world, net, spot) => { const p = net.spots[spot][0] * 3, d = Math.hypot(world[p] - at[0], world[p + 1] - at[1], world[p + 2] - at[2]) / radius; if (d >= 1) return false; out.push([i, spot, (1 - d * d) ** 2]); return true; };
    if (this.style.all) for (const {mesh: i} of this.rows) { const net = netOf(this.model.meshes[i]), world = this.worlds.get(i); for (let spot = 0; spot < net.spots.length; spot++) take(i, world, net, spot); }
    else { const net = netOf(this.model.meshes[mesh]), world = this.worlds.get(mesh), seen = new Set(ids.map(i => net.of[i])), rest = [...seen]; while (rest.length) { const spot = rest.pop(); if (!take(mesh, world, net, spot) && !ids.some(i => net.of[i] === spot)) continue; for (const next of net.near[spot]) if (!seen.has(next)) { seen.add(next); rest.push(next); } } }
    if (!out.length) { const net = netOf(this.model.meshes[mesh]), world = this.worlds.get(mesh), far = i => Math.hypot(world[i * 3] - at[0], world[i * 3 + 1] - at[1], world[i * 3 + 2] - at[2]); out.push([mesh, net.of[ids.reduce((a, b) => far(b) < far(a) ? b : a)], 1]); } // A brush finer than the net takes the nearest point.
    return out;
  }
  /** How the bones turn the surface around a point. */
  #turn(i, v) { const {weights, joints} = this.holds.get(i) ?? this.model.meshes[i], all = this.#bones(i), out = [0, 0, 0, 0, 0, 0, 0, 0, 0]; if (!weights) return [0, 1, 2, 4, 5, 6, 8, 9, 10].map(k => all[k]); for (let k = v * 4; k < v * 4 + 4; k++) { const w = weights[k], m = joints[k] * 16; if (w) for (let r = 0; r < 9; r++) out[r] += w * all[m + (r / 3 | 0) * 4 + r % 3]; } return out; }
  #bones(i) { this.known ??= new Map(); if (!this.known.has(i)) this.known.set(i, this.matrices(i)); return this.known.get(i); }
  #moves(i) { if (!this.moved.has(i)) { const {count} = this.model.meshes[i]; this.moved.set(i, {by: new Float32Array(count * 3), old: movesOf(this.recipe.mesh?.[i]?.move, count)}); } return this.moved.get(i); }
  /** Moves spots by vectors in the space of the mesh: [[mesh, spot, vector, how much]]. With both sides each has its mirror; where the two meet they agree. */
  #push(list, set, both = this.style.both) {
    const all = new Map(), add = (i, spot, vector, by) => { const name = i * 2097152 + spot, row = all.get(name); if (row) { row.sum = row.sum.map((v, k) => v + vector[k] * by); row.all += by; row.most = Math.max(row.most, by); } else all.set(name, {i, spot, sum: vector.map(v => v * by), all: by, most: by}); };
    for (const [i, spot, vector, by] of list) { add(i, spot, vector, by); if (both) { const other = across(netOf(this.model.meshes[i]), spot); if (other >= 0) add(i, other, [-vector[0], vector[1], vector[2]], by); } }
    for (const {i, spot, sum, all: shares, most} of all.values()) { const {by} = this.#moves(i), net = netOf(this.model.meshes[i]), world = this.worlds.get(i), first = net.spots[spot][0], way = sum.map(v => v * most / shares), turn = this.#turn(i, first); for (const v of net.spots[spot]) { const before = [by[v * 3], by[v * 3 + 1], by[v * 3 + 2]]; for (let k = 0; k < 3; k++) by[v * 3 + k] = set ? way[k] : before[k] + way[k]; const step = turned(turn, by[v * 3] - before[0], by[v * 3 + 1] - before[1], by[v * 3 + 2] - before[2]); for (let k = 0; k < 3; k++) world[v * 3 + k] += step[k]; } }
  }

  /** The place is held and follows the pointer: the start, and then how many pixels it went. */
  hold(place) { this.held = {list: this.#under(place).map(([i, spot, by]) => [i, spot, by, inverse(this.#turn(i, netOf(this.model.meshes[i]).spots[spot][0]))]), metres: place.metres}; }
  drag(dx, dy) { const by = this.held.metres, way = [0, 1, 2].map(k => this.right[k] * dx * by - this.up[k] * dy * by); this.#push(this.held.list.map(([i, spot, share, back]) => [i, spot, turned(back, ...way), share]), true); }

  /** One dab of the other tools. */
  dab(place) {
    const {tool, by: strength} = this.style, list = this.#under(place), radius = this.style.size * place.metres; if (["follow", "leave", "blend"].includes(tool)) return this.#weigh(list, strength);
    const own = tool === "even" || tool === "reset", spots = new Map(list.map(row => [row[0] * 2097152 + row[1], row])); if (own && this.style.both) for (const [i, spot, by] of list) { const other = across(netOf(this.model.meshes[i]), spot), name = i * 2097152 + other; if (other >= 0 && !(spots.get(name)?.[2] >= by)) spots.set(name, [i, other, by]); } // Each side is evened by its own form.
    const rows = []; for (const [i, spot, by] of spots.values()) { const mesh = this.model.meshes[i], net = netOf(mesh), first = net.spots[spot][0], world = this.worlds.get(i);
      if (tool === "reset") { const {by: now, old} = this.#moves(i); rows.push([i, spot, [0, 1, 2].map(k => -(now[first * 3 + k] + old[first * 3 + k])), by * strength]); continue; }
      const turn = this.#turn(i, first); if (tool === "even") { const around = net.near[spot]; if (!around.length) continue; const sum = [0, 0, 0]; for (const next of around) { const p = net.spots[next][0] * 3; for (let k = 0; k < 3; k++) sum[k] += world[p + k]; } rows.push([i, spot, turned(inverse(turn), ...sum.map((v, k) => v / around.length - world[first * 3 + k])), by * strength]); continue; }
      let best = null, least = Infinity; for (const v of net.spots[spot]) { const n = [0, 1, 2].map(k => mesh.normals?.[v * 3 + k] ?? 0), seen = turned(turn, ...n), toward = seen[0] * this.away[0] + seen[1] * this.away[1] + seen[2] * this.away[2]; if (toward < least) { least = toward; best = n; } } // Of two sides of a cloth, the one that is seen.
      const size = Math.hypot(...best) || 1; rows.push([i, spot, best.map(v => v / size * radius * (tool === "shrink" ? -.12 : .12)), by * strength]); }
    this.#push(rows, false, this.style.both && !own);
  }
  #weigh(list, strength) {
    const {tool, bone, both} = this.style; for (const [i, spot, share] of list) { const mesh = this.model.meshes[i]; if (!mesh.weights) continue; const net = netOf(mesh), names = mesh.bones.map(id => this.model.bones.get(id)?.name ?? ""); if (!this.holds.has(i)) this.holds.set(i, {weights: mesh.weights.slice(), joints: mesh.joints.slice()}); const now = this.holds.get(i);
      const read = v => { const out = new Map(); for (let k = v * 4; k < v * 4 + 4; k++) if (now.weights[k]) out.set(now.joints[k], (out.get(now.joints[k]) ?? 0) + now.weights[k]); return out; };
      const write = (spot, all) => { let own = [...all].filter(([, w]) => w > LEAST).sort((a, b) => b[1] - a[1]).slice(0, MOST); if (!own.length) own = [[...all][0]]; const sum = own.reduce((total, [, w]) => total + w, 0); for (const v of net.spots[spot]) for (let k = 0; k < 4; k++) { now.joints[v * 4 + k] = own[k]?.[0] ?? 0; now.weights[v * 4 + k] = (own[k]?.[1] ?? 0) / sum; } };
      const change = (spot, ...wanted) => { const all = read(net.spots[spot][0]), by = share * strength; if (tool === "blend") { const around = net.near[spot]; if (!around.length) return; const sum = new Map([...all].map(([j, w]) => [j, w * (1 - by)])); for (const next of around) for (const [j, w] of read(net.spots[next][0])) sum.set(j, (sum.get(j) ?? 0) + w * by / around.length); return write(spot, sum); }
        const own = [...new Set(wanted)].map(name => names.indexOf(name)).filter(joint => joint >= 0); if (!own.length) return; const held = own.reduce((sum, joint) => sum + (all.get(joint) ?? 0), 0), next = tool === "follow" ? held + (1 - held) * by : held * (1 - by), rest = 1 - held;
        for (const [j, w] of all) if (!own.includes(j)) all.set(j, rest > 1e-6 ? w * (1 - next) / rest : 0); for (const joint of own) { const w = all.get(joint) ?? 0; all.set(joint, next < held ? w * next / held : w + (next - held) / own.length); }
        if (rest <= 1e-6 && next < 1) { let up = this.model.bones.get(this.model.bones.get(mesh.bones[own[0]])?.parent), other = -1; while (up && (other = mesh.bones.indexOf(up.id)) < 0) up = this.model.bones.get(up.parent); if (other < 0 || own.includes(other)) return; all.set(other, 1 - next); } write(spot, all); }; // What lets go of its only bone goes to the one above it.
      const other = both ? across(net, spot) : -1, twin = names.includes(otherSide(bone ?? "")) ? otherSide(bone) : bone; if (other === spot) change(spot, bone, twin); else { change(spot, bone); if (other >= 0) change(other, twin); } }
  }

  /** ``mesh`` of the recipe with what this touch did, or undefined when nothing is left. */
  kept() {
    const out = {...this.recipe.mesh}; for (const [i, {by, old}] of this.moved) { const {count} = this.model.meshes[i], sum = old.slice(); for (let k = 0; k < sum.length; k++) sum[k] += by[k]; const row = {...out[i], n: count}, move = movesText(sum); if (move) row.move = move; else delete row.move; out[i] = row; }
    for (const [i, hold] of this.holds) { const mesh = this.model.meshes[i], row = {...out[i], n: mesh.count}, text = holdText(hold, plainOf(mesh)); if (text) row.hold = text; else delete row.hold; out[i] = row; }
    for (const [i, row] of Object.entries(out)) if (!row.move && !row.hold) delete out[i]; return Object.keys(out).length ? out : undefined;
  }
}
/** The bones that hold a triangle, the strongest first: [[name, share]]. */
export function bonesAt(model, mesh, ids) { const sum = new Map(); if (!mesh.weights) return []; for (const v of ids) for (let k = v * 4; k < v * 4 + 4; k++) if (mesh.weights[k]) { const name = model.bones.get(mesh.bones[mesh.joints[k]])?.name; if (name) sum.set(name, (sum.get(name) ?? 0) + mesh.weights[k] / ids.length); } return [...sum].sort((a, b) => b[1] - a[1]); }
/** How far each triangle follows a bone, 0 to 1, in the order of the parts. */
export function followOf(model, mesh, name) { const joint = mesh.bones.findIndex(id => model.bones.get(id)?.name === name), lists = mesh.whole ?? mesh.parts, out = new Float32Array(lists.reduce((sum, list) => sum + list.length / 3, 0)); let t = 0; if (joint < 0 || !mesh.weights) return out; for (const list of lists) for (let k = 0; k < list.length; k += 3, t++) for (let r = 0; r < 3; r++) for (let at = list[k + r] * 4, end = at + 4; at < end; at++) if (mesh.joints[at] === joint) out[t] += mesh.weights[at] / 3; return out; }
