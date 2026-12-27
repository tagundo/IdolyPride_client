#!/usr/bin/env node
// SPDX-License-Identifier: AGPL-3.0-or-later
// Makes mods from recipes with the same code as the editor page, and gives them to a running server.
// usage: node tools/make_mod.mjs http://127.0.0.1:8080 recipes.json
// recipes.json: [{"name": "Red", "recipe": {"v": 1, "kind": "body", "asset": "ktn-idol-02", "colors": [...]}}]
import {readFile} from "node:fs/promises";
import {build, neededFiles} from "../mod-editor/worker.js";
import {writeZip} from "../mod-editor/zip.js";

const [server, path] = process.argv.slice(2), root = server.replace(/\/$/, "") + "/client/mods";
const ask = async (route, options) => { const reply = await fetch(root + route, options); if (!reply.ok) throw new Error(`${route}: ${reply.status} ${await reply.text()}`); return reply; };
const {platform} = await (await ask("")).json(), encode = text => new TextEncoder().encode(text);
for (const {name, recipe} of JSON.parse(await readFile(path, "utf8"))) {
  const files = {}; for (const [key, file] of Object.entries(neededFiles(recipe))) files[key] = await ask("/original/" + file).then(async reply => new Uint8Array(await reply.arrayBuffer())).catch(error => { if (/thumb/i.test(key)) return undefined; throw error; });
  const objects = build({recipe, files, images: {}, platform}), head = {format: "idoly-mod", version: 1, name, platform, objects: objects.map(([file]) => file), note: recipe};
  const body = writeZip(new Map([["mod.json", encode(JSON.stringify(head))], ...objects.map(([file, raw]) => [file + ".bundle", raw])]));
  const saved = await (await ask("/add", {method: "POST", headers: {"X-Idoly-Mods": "1", "Content-Type": "application/zip"}, body})).json(); console.log(JSON.stringify({id: saved.id, name, objects: objects.map(([file, raw]) => [file, raw.length])}));
}
