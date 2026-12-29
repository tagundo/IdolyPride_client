#!/usr/bin/env node
// SPDX-License-Identifier: AGPL-3.0-or-later
// Makes mods from recipes with the same code as the editor page, and gives them to a running server.
// usage: node tools/make_mod.mjs http://127.0.0.1:8080 recipes.json
// With "through": "glb" or "fbx" the model goes through such a file, as if a 3D program had saved it.
// recipes.json: [{"name": "Red", "recipe": {"v": 1, "kind": "body", "asset": "ktn-idol-02", "colors": [...]}}]
import {readFile} from "node:fs/promises";
import {bodyFor} from "../mod-editor/body.js";
import {build, compare, exportModel, importModel, neededFiles} from "../mod-editor/worker.js";
import {writeZip} from "../mod-editor/zip.js";

const [server, path] = process.argv.slice(2), root = server.replace(/\/$/, "") + "/client/mods";
const ask = async (route, options) => { const reply = await fetch(root + route, options); if (!reply.ok) throw new Error(`${route}: ${reply.status} ${await reply.text()}`); return reply; };
const {platform} = await (await ask("")).json(), encode = text => new TextEncoder().encode(text);
const original = async file => new Uint8Array(await (await ask("/original/" + file)).arrayBuffer());
for (const {name, recipe, through} of JSON.parse(await readFile(path, "utf8"))) {
  const files = {}; for (const [key, file] of Object.entries(neededFiles(recipe))) files[key] = await original(file).catch(error => { if (/thumb|figure/i.test(key)) return undefined; throw error; });
  const body = await bodyFor(recipe, original, pairs => compare({donor: files.donor, original: files.original, pairs}));
  const bodies = {}; for (const {id, asset} of recipe.grafts ?? []) bodies[id] = await bodyFor({kind: recipe.kind, asset: recipe.asset, donor: asset}, original, pairs => compare({donor: files["graft" + id], original: files.original, pairs}));
  const objects = build({recipe, files, images: {}, platform, body, bodies}); if (through) { const [file, raw] = objects[0]; objects[0][1] = importModel({raw, file: await exportModel({raw, name: file, format: through})}).raw; }
  const head = {format: "idoly-mod", version: 1, name, platform, objects: objects.map(([file]) => file), note: recipe};
  const packed = writeZip(new Map([["mod.json", encode(JSON.stringify(head))], ...objects.map(([file, raw]) => [file + ".bundle", raw])]));
  const saved = await (await ask("/add", {method: "POST", headers: {"X-Idoly-Mods": "1", "Content-Type": "application/zip"}, body: packed})).json(); console.log(JSON.stringify({id: saved.id, name, objects: objects.map(([file, raw]) => [file, raw.length])}));
}
