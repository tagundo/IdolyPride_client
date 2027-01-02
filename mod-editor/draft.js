// SPDX-License-Identifier: AGPL-3.0-or-later
// What is being edited stays on the device, also when the app closes before it is saved as a mod.
// The server keeps the steps (src/idoly_local/mod_drafts.py); every picture and 3D file goes there once.

const LATER = 1200, TEXT = 6 * 1024 * 1024; // Milliseconds after a change, and the most that the steps may need as text.
const post = (body, type = "application/json") => ({method: "POST", headers: {"X-Idoly-Mods": "1", "Content-Type": type}, body});
const mark = () => [...crypto.getRandomValues(new Uint8Array(8))].map(v => v.toString(16).padStart(2, "0")).join("");

/** The steps around the present one whose text fits; the farthest are left out first. */
export function around(steps, step, size, most) {
  let from = step, to = step, sum = size(steps[step]); for (let near = 1; near < steps.length; near++) for (const at of [step - near, step + near]) { const row = steps[at]; if (!row || at < from - 1 || at > to + 1) continue; if (sum + size(row) > most) continue; sum += size(row); from = Math.min(from, at); to = Math.max(to, at); }
  return {steps: steps.slice(from, to + 1), step: step - from};
}

export class Draft {
  #make; #timer; #work = Promise.resolve(); #closed = false;
  /** ``ask``: the page's way to the server. ``told``: gets the list of drafts after each change. ``names``: files that the server has already. */
  constructor(ask, told, {id = mark(), names = new Map()} = {}) { Object.assign(this, {ask, told, id, names, kept: false, turns: new WeakMap()}); }
  /** A picture was painted on, in place: what the server has of it is old. */
  touched(raw) { this.names.delete(raw); this.turns.set(raw, (this.turns.get(raw) ?? 0) + 1); }
  /** A change was made. ``make`` tells what to keep when it is time: {kind, asset, mod, steps, step}, or null for nothing. */
  later(make, wait = LATER) { this.#make = make; clearTimeout(this.#timer); this.#timer = setTimeout(() => this.now(), wait); }
  /** Keeps it at once. Resolves to whether the device has the latest state. */
  now() {
    clearTimeout(this.#timer); const make = this.#make; this.#make = null;
    if (make && !this.#closed) this.#work = this.#work.then(() => this.#write(make())).catch(error => { console.error(error); this.kept = false; this.#make ??= make; });
    return this.#work.then(() => this.kept);
  }
  async #write(row, again = false) {
    if (this.#closed) return; if (!row) { if (this.kept) await this.#remove(); this.kept = false; return; }
    const name = async raw => { if (!raw) return null; if (this.names.has(raw)) return this.names.get(raw); const turn = this.turns.get(raw), {file} = await (await this.ask(`draft/${this.id}/file`, post(raw, "application/octet-stream"))).json(); if (this.turns.get(raw) === turn) this.names.set(raw, file); return file; }; // Painting may go on meanwhile.
    const {steps, step} = around(row.steps, row.step, ({recipe}) => recipe.length * 2, TEXT), rows = []; for (const {recipe, images, base} of steps) { const own = {}; for (const [key, raw] of Object.entries(images)) own[key] = await name(raw); rows.push({recipe, images: own, base: await name(base)}); }
    const send = () => this.ask("draft", post(JSON.stringify({id: this.id, kind: row.kind, asset: row.asset, mod: row.mod ?? null, steps: rows, step})));
    let reply; try { reply = await send(); } catch (error) { if (error.message !== "mod_unknown" || again) throw error; this.names.clear(); return this.#write(row, true); } // Another page took the draft away, with its files.
    const used = new Set(steps.flatMap(({images, base}) => [...Object.values(images), base])); for (const raw of this.names.keys()) if (!used.has(raw)) this.names.delete(raw); // The server drops them as well.
    this.kept = true; this.told((await reply.json()).drafts);
  }
  async #remove() { this.told((await (await this.ask("draft/remove", post(JSON.stringify({id: this.id})))).json()).drafts); this.names.clear(); }
  /** It was saved as a mod, or is not wanted any more. */
  async end() { this.#closed = true; clearTimeout(this.#timer); await this.#work; await this.#remove(); this.kept = false; }
}

/** A draft as the editor goes on with it. Pictures need much memory: of the steps around, only those are brought back that need few more. */
export async function resume(ask, id, more = 3) {
  const row = await (await ask("draft/" + id)).json(), filesOf = ({images, base}) => [...Object.values(images), ...base ? [base] : []], wanted = new Set(filesOf(row.steps[row.step])), most = wanted.size + more;
  const {steps, step} = around(row.steps, row.step, now => { const all = new Set([...wanted, ...filesOf(now)]); if (all.size > most) return 2; all.forEach(key => wanted.add(key)); return 0; }, 1);
  const files = new Map(await Promise.all([...wanted].map(async key => [key, new Uint8Array(await (await ask(`draft/${id}/${key}`)).arrayBuffer())])));
  return {kind: row.kind, asset: row.asset, mod: row.mod, step, steps: steps.map(({recipe, images, base}) => ({recipe, images: Object.fromEntries(Object.entries(images).map(([name, key]) => [name, files.get(key)])), base: files.get(base) ?? undefined})), names: new Map([...files].map(([key, raw]) => [raw, key]))};
}
