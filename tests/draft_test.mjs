// When the page keeps an unfinished edit, and what it brings back.
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {Draft, around, resume} from "../mod-editor/draft.js";
console.error = () => {};
/** The rules of src/idoly_local/mod_drafts.py that matter here. */
class Server {
  drafts = new Map(); files = new Map(); calls = []; broken = false; slow = 0;
  ask = async (path, options) => {
    await new Promise(done => setTimeout(done, this.slow)); if (this.broken) throw new Error("server_unreachable"); this.calls.push(path); const json = value => ({json: async () => structuredClone(value), arrayBuffer: async () => value.slice().buffer}), list = () => json({drafts: [...this.drafts.values()].map(row => row.id)}); if (options) assert.equal(options.headers["X-Idoly-Mods"], "1");
    if (path.endsWith("/file")) { const raw = options.body, key = createHash("sha256").update(raw).digest("hex"); this.files.set(key, raw.slice()); return json({file: key}); }
    if (path === "draft/remove") { this.drafts.delete(JSON.parse(options.body).id); this.files.clear(); return list(); }
    if (path === "draft") { const row = JSON.parse(options.body), used = new Set(row.steps.flatMap(step => [...Object.values(step.images), ...step.base ? [step.base] : []])); for (const key of used) if (!this.files.has(key)) throw new Error("mod_unknown"); for (const key of this.files.keys()) if (!used.has(key)) this.files.delete(key); this.drafts.set(row.id, row); return list(); }
    const [, id, key] = path.split("/"); return json(key ? this.files.get(key) : this.drafts.get(id));
  };
}
const picture = value => new Uint8Array(8).fill(value), red = picture(1), blue = picture(2), model = picture(9), state = (recipe, images = {}, base) => ({recipe: JSON.stringify(recipe), images, base});
const row = (steps, step = steps.length - 1) => () => ({kind: "body", asset: "ktn-idol-02", mod: undefined, steps, step});

{ // One change after the other is kept once, and a picture goes over only once.
  const server = new Server(), told = [], draft = new Draft(server.ask, rows => told.push(rows)); assert.match(draft.id, /^[0-9a-f]{16}$/);
  const steps = [state({v: 1}), state({v: 2}, {col: red})]; draft.later(row(steps.slice(0, 1))); draft.later(row(steps)); assert.equal(server.calls.length, 0); assert.equal(await draft.now(), true);
  assert.deepEqual(server.calls, [`draft/${draft.id}/file`, "draft"]); assert.deepEqual(told, [[draft.id]]);
  steps.push(state({v: 3}, {col: red, sdw: blue}, model)); draft.later(row(steps)); await draft.now(); assert.equal(server.calls.filter(path => path.endsWith("/file")).length, 3); assert.equal(server.drafts.get(draft.id).mod, null);
  const back = await resume(server.ask, draft.id); assert.equal(back.step, 2); assert.equal(back.steps.length, 3); assert.equal(back.steps[0].base, undefined); assert.deepEqual(back.steps[2].base, model); assert.equal(back.steps[1].images.col, back.steps[2].images.col); assert.deepEqual(back.steps[2].images, {col: red, sdw: blue});
  const next = new Draft(server.ask, () => {}, back), before = server.calls.length; assert.equal(next.id === draft.id, false); // The editor gives the id as well.
  const same = new Draft(server.ask, () => {}, {id: draft.id, names: back.names}); same.later(row(back.steps)); await same.now(); assert.deepEqual(server.calls.slice(before), ["draft"]); // Nothing is sent again.
  draft.later(row(steps.slice(0, 1), 0)); await draft.now(); assert.equal(server.files.size, 0); steps.length = 2; draft.later(row(steps)); await draft.now(); assert.equal(server.files.size, 1); // A picture that the server dropped goes again.
  draft.later(() => null); assert.equal(await draft.now(), false); assert.equal(server.drafts.size, 0); draft.later(() => null); const calls = server.calls.length; await draft.now(); assert.equal(server.calls.length, calls); // Back to the saved state.
}
{ // A change waits for a moment of rest.
  const server = new Server(), draft = new Draft(server.ask, () => {}); draft.later(row([state({})])); await new Promise(done => setTimeout(done, 700)); draft.later(row([state({}), state({v: 2})])); await new Promise(done => setTimeout(done, 700)); assert.equal(server.calls.length, 0); await new Promise(done => setTimeout(done, 700)); assert.deepEqual(server.calls, ["draft"]); assert.equal(server.drafts.get(draft.id).steps.length, 2);
}
{ // Without the server the page knows that nothing is kept, and tries again later.
  const server = new Server(), draft = new Draft(server.ask, () => {}); server.broken = true; draft.later(row([state({}, {col: red})])); assert.equal(await draft.now(), false); server.broken = false; assert.equal(await draft.now(), true); assert.equal(server.drafts.size, 1);
}
{ // Saved as a mod: a write that was under way does not bring it back.
  const server = new Server(), draft = new Draft(server.ask, () => {}); server.slow = 20; draft.later(row([state({}, {col: red})])); draft.now(); draft.later(row([state({v: 2})])); await draft.end(); await new Promise(done => setTimeout(done, 100)); assert.equal(server.drafts.size, 0); draft.later(row([state({})])); assert.equal(await draft.now(), false); assert.equal(server.drafts.size, 0);
}
{ // Another page threw the draft away while this one still had it open.
  const server = new Server(), draft = new Draft(server.ask, () => {}); draft.later(row([state({}, {col: red})])); await draft.now(); server.drafts.clear(); server.files.clear(); draft.later(row([state({v: 2}, {col: red})])); assert.equal(await draft.now(), true); assert.equal(server.drafts.size, 1);
}
{ // Few pictures come back at once; the steps stay next to each other.
  const server = new Server(), draft = new Draft(server.ask, () => {}), steps = Array.from({length: 9}, (_, n) => state({n}, {col: picture(20 + n)})); draft.later(row(steps, 4)); await draft.now(); const back = await resume(server.ask, draft.id, 3); assert.equal(back.names.size, 4); assert.deepEqual(back.steps.map(step => JSON.parse(step.recipe).n), [2, 3, 4, 5]); assert.equal(back.step, 2);
  const plain = Array.from({length: 9}, (_, n) => state({n})); draft.later(row(plain, 3)); await draft.now(); assert.equal((await resume(server.ask, draft.id)).steps.length, 9);
  assert.deepEqual(around([5, 1, 9, 1, 1], 1, n => n, 7), {steps: [5, 1], step: 1}); assert.deepEqual(around([1, 1, 1, 1], 0, n => n, 3), {steps: [1, 1, 1], step: 0}); assert.deepEqual(around([99], 0, n => n, 3), {steps: [99], step: 0});
}
