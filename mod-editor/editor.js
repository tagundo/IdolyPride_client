// SPDX-License-Identifier: AGPL-3.0-or-later
// The page: the list of mods, the choice of an outfit, and the editor.
import {Bundle} from "./bundle.js";
import {LIMIT, MEASURES, Model, colorRule, outlines, pictures, recolor, sameCut, shape, takePictures} from "./model.js";
import {LOOK_FILES, Look} from "./look.js";
import {bodyFor} from "./body.js";
import {Actor, Motion} from "./motion.js";
import {decodePng} from "./png.js";
import {View} from "./view.js";
import {ICON, boxOf, clothOnly, sticker} from "./icon.js";
import {dressed, leaveOut, nameOf, piecesOf, together} from "./pieces.js";
import {hiddenIn, neededFiles} from "./worker.js";
import {readZip, writeZip} from "./zip.js";

const page = document.getElementById("page"), notice = document.getElementById("notice"), params = new URLSearchParams(location.search);
let language = params.get("lang"), state, catalog, screen = 0;
const t = (ko, ja, en) => language === "ja" ? ja : language === "en" ? en : ko;

function h(tag, props = {}, ...children) {
  const node = document.createElement(tag); for (const [key, value] of Object.entries(props)) { if (key.startsWith("on")) node.addEventListener(key.slice(2), value); else if (key in node && key !== "list") node[key] = value; else node.setAttribute(key, value); }
  node.append(...children.flat().filter(child => child !== null && child !== undefined && child !== false)); return node;
}
let hide; const say = text => { notice.textContent = text; notice.hidden = false; clearTimeout(hide); hide = setTimeout(() => { notice.hidden = true; }, 5000); };

const ERRORS = () => ({
  mod_resources_missing: t("게임 자료가 아직 준비되지 않았습니다.", "ゲームデータがまだ準備できていません。", "The game data is not ready yet."),
  mod_original_missing: t("원본 파일을 받지 못했습니다. 인터넷 연결과 ‘빠진 자료 자동 받기’ 설정을 확인해 주세요.", "元のファイルを取得できませんでした。接続と自動ダウンロードの設定を確認してください。", "The original file could not be downloaded. Check the connection and the automatic download setting."),
  mod_invalid: t("이 앱의 모드 파일이 아닙니다.", "このアプリのMODファイルではありません。", "This is not a mod file of this app."), mod_bundle_invalid: t("모드 안의 파일이 손상되었습니다.", "MOD内のファイルが壊れています。", "A file in the mod is damaged."),
  mod_object_unsupported: t("이 모드는 의상과 머리가 아닌 파일을 바꾸려고 해서 넣지 않았습니다.", "衣装と髪以外を変更するMODのため追加しませんでした。", "This mod changes files other than outfits and hair, so it was not added."),
  mod_original_unknown: t("이 게임 자료에 없는 의상입니다.", "このゲームデータにない衣装です。", "This outfit is not in the installed game data."), mod_size_limit: t("파일이 너무 큽니다.", "ファイルが大きすぎます。", "The file is too large."),
  mod_too_many: t("모드를 더 보관할 수 없습니다. 안 쓰는 모드를 지워 주세요.", "これ以上保存できません。不要なMODを削除してください。", "No more mods can be kept. Delete some you do not use."), mod_name_invalid: t("이름을 1~80자로 적어 주세요.", "名前は1~80文字で入力してください。", "Enter a name of 1 to 80 characters."),
  mod_storage_failed: t("저장 공간에 쓰지 못했습니다.", "保存領域に書き込めませんでした。", "The storage could not be written."), editor_cut_differs: t("옷의 모양이 달라 색을 가져올 수 없습니다.", "形が異なるため色を使えません。", "The cut differs, so its colours do not fit."),
  file_invalid: t("3D 파일을 읽지 못했습니다. GLB 또는 바이너리 FBX인지 확인해 주세요.", "3Dファイルを読めませんでした。GLBまたはバイナリFBXか確認してください。", "The 3D file could not be read. It has to be a GLB or a binary FBX."), fbx_text: t("텍스트 형식의 FBX입니다. 바이너리 FBX나 GLB로 저장해 주세요.", "テキスト形式のFBXです。バイナリFBXかGLBで保存してください。", "This is an FBX in text form. Save it as binary FBX or GLB."),
  file_compressed: t("압축된 GLB입니다. 압축(Draco 등)을 끄고 다시 저장해 주세요.", "圧縮されたGLBです。圧縮(Dracoなど)を切って保存し直してください。", "This GLB is compressed. Turn off compression (such as Draco) and save it again."), file_without_mesh: t("3D 파일에 모델이 없습니다.", "3Dファイルにモデルがありません。", "There is no model in the 3D file."), file_too_many_points: t("모델의 점이 너무 많습니다. 65,000개 아래로 줄여 주세요.", "モデルの頂点が多すぎます。65,000個未満に減らしてください。", "The model has too many points. Keep it below 65,000."),
  model_mesh_unsupported: t("이 모델의 형식은 아직 고칠 수 없습니다.", "このモデル形式はまだ編集できません。", "This model format cannot be edited yet."), webgl_unavailable: t("이 기기의 웹 화면이 3D 보기를 지원하지 않습니다. iOS는 15 이상이 필요합니다.", "この端末は3D表示に対応していません。iOSは15以上が必要です。", "This device cannot show the 3D view. iOS 15 or later is needed.")});
const explain = error => ERRORS()[error?.message] ?? t("처리하지 못했습니다", "処理できませんでした", "It did not work") + ` (${error?.message ?? error})`;
const guard = action => async (...rest) => { try { return await action(...rest); } catch (error) { console.error(error); say(explain(error)); } };

async function ask(path, options) {
  const reply = await fetch("../" + path, options).catch(() => { throw new Error("server_unreachable"); }); if (!reply.ok) throw new Error((await reply.json().catch(() => ({}))).error ?? "http_" + reply.status); return reply;
}
const send = async (path, body) => { state = await (await ask(path, {method: "POST", headers: {"X-Idoly-Mods": "1", "Content-Type": body instanceof Uint8Array ? "application/zip" : "application/json"}, body: body instanceof Uint8Array ? body : JSON.stringify(body)})).json(); return state; };
const originals = new Map();
const original = name => { let file = originals.get(name); if (!file) { file = ask("original/" + encodeURIComponent(name)).then(async reply => new Uint8Array(await reply.arrayBuffer())); file.catch(() => originals.delete(name)); originals.set(name, file); if (originals.size > 12) originals.delete(originals.keys().next().value); } return file; };

// ---- The worker ----
let worker, jobs = new Map(), count = 0;
function work(job, data, progress) {
  if (!worker) { worker = new Worker("worker.js", {type: "module"}); worker.onmessage = ({data: {id, value, error, share}}) => { const row = jobs.get(id); if (!row) return; if (share !== undefined) return row.progress?.(share); jobs.delete(id); error ? row.no(new Error(error)) : row.yes(value); };
    worker.onerror = () => { for (const row of jobs.values()) row.no(new Error("worker_failed")); jobs.clear(); worker = null; }; }
  return new Promise((yes, no) => { jobs.set(++count, {yes, no, progress}); worker.postMessage({id: count, job, data}); });
}

/** A picture in the size of a texture, from the bottom as Unity keeps it. ``alpha``: whether the file says what is transparent. */
async function readPicture(blob, {width, height}) {
  const exact = decodePng(new Uint8Array(await blob.arrayBuffer())); if (exact?.width === width && exact.height === height) return {pixels: flip(exact.pixels, width, height).data, alpha: exact.alpha};
  const picture = await createImageBitmap(blob, {premultiplyAlpha: "none", colorSpaceConversion: "none"}), sheet = h("canvas", {width, height}), pen = sheet.getContext("2d", {willReadFrequently: true}); pen.drawImage(picture, 0, 0, width, height); return {pixels: flip(pen.getImageData(0, 0, width, height).data, width, height).data, alpha: true};
}

/** Gives a file to the device: through the app when there is one, otherwise as a browser download. */
async function give(name, path, blob) {
  if (blob) path = (await (await ask("share", {method: "POST", headers: {"X-Idoly-Mods": "1", "Content-Type": blob.type}, body: blob})).json()).path;
  const url = new URL("../" + path, location.href).href, native = window.webkit?.messageHandlers?.idolyMods;
  if (native) native.postMessage({save: name, url}); else if (window.IdolyMods) window.IdolyMods.save(name, url); else h("a", {href: url, download: name}).click();
}
const choose = accept => new Promise(done => { const input = h("input", {type: "file", accept}); input.onchange = () => done(input.files[0] ?? null); input.oncancel = () => done(null); input.click(); }); // Older web views do not tell when nothing was chosen: never wait for it with locked buttons.

const personOf = key => catalog.characters.find(row => row.id === key), itemOf = (kind, asset) => (kind === "body" ? catalog.bodies : catalog.hairs).find(row => row.asset === asset);
const label = (kind, asset) => { const item = itemOf(kind, asset); return item ? `${personOf(item.character)?.name ?? item.character} · ${item.name}` : asset; };
const thumbs = new Map(); let watcher;
function thumb(kind, asset) {
  const node = h("canvas", {width: 256, height: 256, ariaHidden: "true"}); node.draw = async () => { const name = `img_${kind === "body" ? "cos" : "hair"}_thumb_${asset}`;
    try { if (!thumbs.has(name)) thumbs.set(name, original(name).then(raw => work("thumb", {raw: raw.slice()}))); const {pixels, width, height} = await thumbs.get(name); node.width = width; node.height = height; node.getContext("2d").putImageData(flip(pixels, width, height), 0, 0); } catch { thumbs.delete(name); } };
  watcher ??= new IntersectionObserver(rows => rows.forEach(row => { if (row.isIntersecting) { watcher.unobserve(row.target); row.target.draw(); } }), {rootMargin: "200px"}); watcher.observe(node); return node;
}
const flip = (pixels, width, height) => { const out = new ImageData(width, height); for (let y = 0; y < height; y++) out.data.set(pixels.subarray(y * width * 4, (y + 1) * width * 4), (height - 1 - y) * width * 4); return out; };
/** For the back button of Android: whether the page itself had somewhere to go back to. */
window.editorBack = () => { const button = page.querySelector("header button"); button?.click(); return Boolean(button); };
const show = (...nodes) => { screen++; page.replaceChildren(...nodes.flat().filter(Boolean)); scrollTo(0, 0); return screen; };

// ---- The list of mods ----
const restartCard = () => state.restart && h("section", {className: "card warn"}, h("strong", {}, t("다시 시작하면 적용됩니다", "再起動すると反映されます", "Restart to apply")), h("p", {}, t("앱을 완전히 닫았다가 다시 열고 게임을 시작해 주세요. 바뀐 의상만 새로 받습니다.", "アプリを完全に閉じて開き直し、ゲームを開始してください。変わった衣装だけを読み直します。", "Close the app completely, open it again and start the game. Only the changed outfits are loaded again.")));
function home() {
  const rows = state.mods.map(mod => { const note = mod.note ?? {}, usable = mod.platform === state.platform;
    const what = note.asset ? label(note.kind, note.asset) : mod.objects.map(row => row.name).join(", "), remove = h("button", {className: "bad", type: "button"}, t("삭제", "削除", "Delete"));
    remove.onclick = guard(async () => { if (remove.dataset.sure) { await send("remove", {id: mod.id}); home(); } else { remove.dataset.sure = "1"; remove.textContent = t("정말 삭제", "本当に削除", "Really delete"); setTimeout(() => { delete remove.dataset.sure; remove.textContent = t("삭제", "削除", "Delete"); }, 4000); } });
    return h("article", {className: "card"}, h("div", {className: "row"}, h("div", {className: "grow"}, h("strong", {}, mod.name), h("p", {className: "soft"}, what), !usable && h("p", {className: "soft"}, t("다른 종류의 기기용입니다.", "別の種類の端末用です。", "Made for the other kind of device."))),
      h("input", {type: "checkbox", className: "switch", checked: mod.enabled && usable, disabled: !usable, ariaLabel: t("켜기", "オン", "On") + ": " + mod.name, onchange: guard(async event => { try { await send("enable", {id: mod.id, enabled: event.target.checked}); } finally { home(); } })})),
      h("div", {className: "row"}, note.asset && usable && h("button", {type: "button", onclick: guard(() => reopen(mod))}, t("고치기", "編集", "Edit")), h("button", {type: "button", onclick: guard(() => give(mod.name.replace(/[\\/:*?"<>|]+/g, "_") + ".zip", "export/" + mod.id))}, t("ZIP으로 내보내기", "ZIPで書き出す", "Export as ZIP")), remove)); });
  show(h("header", {className: "row"}, h("h1", {className: "grow"}, t("의상 모드", "衣装MOD", "Outfit mods"))), restartCard(),
    h("p", {className: "soft"}, t("이 기기의 게임에만 적용됩니다. 원본은 바뀌지 않아서 끄거나 지우면 원래 의상으로 돌아옵니다.", "この端末のゲームだけに反映されます。元データは変わらないので、オフや削除で元の衣装に戻ります。", "Mods apply to the game on this device only. The originals stay as they are: turn a mod off or delete it to get them back.")),
    h("div", {className: "row"}, h("button", {type: "button", className: "main", onclick: guard(() => pick({kind: "body"}))}, t("새로 만들기", "新しく作る", "Make a new one")), h("button", {type: "button", onclick: guard(install)}, t("ZIP 가져오기", "ZIPを読み込む", "Import a ZIP"))),
    rows.length ? rows : h("section", {className: "card"}, t("아직 모드가 없습니다.", "まだMODがありません。", "There are no mods yet.")));
}
async function install() {
  const file = await choose(".zip,application/zip"); if (!file) return; const files = await readZip(new Uint8Array(await file.arrayBuffer())), head = files.get("mod.json"); if (!head) throw new Error("mod_invalid");
  let row; try { row = JSON.parse(new TextDecoder().decode(head)); } catch { throw new Error("mod_invalid"); } if (row?.format !== "idoly-mod" || !Array.isArray(row.objects)) throw new Error("mod_invalid");
  let objects = row.objects.map(name => [name, files.get(name + ".bundle")]); if (objects.some(([, raw]) => !raw)) throw new Error("mod_invalid"); if (row.platform !== state.platform) { say(t("이 기기용으로 바꾸는 중입니다.", "この端末用に変換しています。", "Converting for this device.")); objects = await work("convert", {files: objects.map(([name, raw]) => [name, raw.slice()]), platform: state.platform}); }
  await send("add", pack(row.name, objects, row.note)); home(); say(t("모드를 넣었습니다.", "MODを追加しました。", "The mod was added."));
}
const pack = (name, objects, note) => writeZip(new Map([["mod.json", new TextEncoder().encode(JSON.stringify({format: "idoly-mod", version: 1, name, platform: state.platform, objects: objects.map(([file]) => file), note}))], ...objects.map(([file, raw]) => [file + ".bundle", raw])]));

// ---- The choice of an outfit ----
let lastPerson;
function pick({kind, title, person = lastPerson ?? catalog.characters[0].id, fixed = false, done, back = home, only}) {
  let shown = kind; const grid = h("div", {className: "grid"}), chips = h("div", {className: "chips"}), kinds = h("div", {className: "chips"});
  const fill = () => { lastPerson = person; [...chips.children].forEach(node => node.setAttribute("aria-pressed", node.dataset.id === person)); [...kinds.children].forEach(node => node.setAttribute("aria-pressed", node.dataset.kind === shown));
    const rows = (shown === "body" ? catalog.bodies : catalog.hairs).filter(row => row.character === person && (!only || only(row)));
    grid.replaceChildren(...rows.map(row => h("button", {type: "button", onclick: guard(() => done ? done(row) : edit({recipe: {v: 1, kind: shown, asset: row.asset}}))}, row.thumb ? thumb(shown, row.asset) : h("canvas", {width: 1, height: 1}), h("span", {}, row.name)))); if (!rows.length) grid.replaceChildren(h("p", {}, t("맞는 것이 없습니다.", "該当するものがありません。", "Nothing fits."))); };
  const people = catalog.characters.filter(row => !only || (kind === "body" ? catalog.bodies : catalog.hairs).some(item => item.character === row.id && only(item))); if (!people.some(row => row.id === person) && people.length) person = people[0].id;
  chips.append(...people.map(row => h("button", {type: "button", onclick: () => { person = row.id; fill(); }, "data-id": row.id}, row.name))); if (!fixed && !done) kinds.append(...[["body", t("의상", "衣装", "Outfits")], ["hair", t("머리", "髪型", "Hair")]].map(([key, text]) => h("button", {type: "button", "data-kind": key, onclick: () => { shown = key; fill(); }}, text)));
  show(h("header", {className: "row"}, h("button", {type: "button", onclick: back}, t("← 뒤로", "← 戻る", "← Back")), h("h1", {className: "grow"}, title ?? t("고칠 의상 고르기", "編集する衣装を選ぶ", "Choose what to change"))), kinds.children.length > 0 && kinds, chips, grid); fill();
}

// ---- The editor ----
async function reopen(mod) {
  const recipe = JSON.parse(JSON.stringify(mod.note)), images = {}; if (recipe.baked) return edit({recipe, mod, base: new Uint8Array(await (await ask(`item/${mod.id}/mdl_chr_${recipe.asset}_${recipe.kind}`)).arrayBuffer())}); if (recipe.images?.length) { const model = new Model(new Bundle(new Uint8Array(await (await ask(`item/${mod.id}/mdl_chr_${recipe.asset}_${recipe.kind}`)).arrayBuffer()))); for (const texture of model.textures.values()) if (recipe.images.includes(texture.name)) images[texture.name] = await pixelsOf(texture); recipe.images = undefined; }
  await edit({recipe, images, mod});
}
const pixelsOf = ({raw, levels, width, height, block}) => work("decode", {raw: levels[0].raw.slice(), width, height, block});
const FADE = .3, REST = 1; // Seconds from one motion to the next, and between two rounds of the same one.

let shortcuts; addEventListener("keydown", event => shortcuts?.(event));
async function edit({recipe, images = {}, mod, base}) {
  const item = itemOf(recipe.kind, recipe.asset); if (!item) throw new Error("mod_original_unknown"); const person = personOf(item.character), file = (asset, kind = recipe.kind) => `mdl_chr_${asset}_${kind}`;
  Object.assign(recipe, {v: 1, colors: recipe.colors ?? [], measure: recipe.measure ?? {}, length: recipe.length ?? {}, swing: recipe.swing ?? {}, hidden: recipe.hidden ?? []});
  const canvas = h("canvas", {ariaLabel: t("의상 3D 보기", "衣装の3D表示", "3D view of the outfit"), role: "img"}), hint = h("span", {className: "hint"}, t("불러오는 중…", "読み込み中…", "Loading…")), tabs = h("div", {className: "chips", role: "tablist"}), panel = h("div", {role: "tabpanel"}), save = h("button", {type: "button", className: "main", disabled: true}, t("저장", "保存", "Save"));
  const MOTIONS = {idle: t("대기", "待機", "Standing"), "action-001": t("동작 1", "動作 1", "Motion 1"), "action-002": t("동작 2", "動作 2", "Motion 2"), "change-001": t("갈아입기", "着替え", "Changing"), "changefinish-001": t("갈아입은 뒤", "着替え後", "After changing"), still: t("팔 벌린 자세", "腕を広げた姿勢", "Arms out")};
  const play = h("button", {type: "button"}), moves = h("select", {ariaLabel: t("동작", "動作", "Motion")}, ...Object.entries(MOTIONS).map(([key, name]) => h("option", {value: key}, name)));
  let dirty = false, sure = false; const leave = h("button", {type: "button"}, t("← 뒤로", "← 戻る", "← Back")); leave.onclick = () => { if (dirty && !sure) { sure = true; leave.textContent = t("저장 안 하고 나가기", "保存せずに戻る", "Leave without saving"); setTimeout(() => { sure = false; leave.textContent = t("← 뒤로", "← 戻る", "← Back"); }, 4000); } else home(); };
  const undo = h("button", {type: "button", className: "step", ariaLabel: t("되돌리기", "元に戻す", "Undo"), title: t("되돌리기", "元に戻す", "Undo"), disabled: true}, "↶"), redo = h("button", {type: "button", className: "step", ariaLabel: t("다시 하기", "やり直す", "Redo"), title: t("다시 하기", "やり直す", "Redo"), disabled: true}, "↷");
  const here = show(h("header", {className: "row"}, leave, h("h1", {className: "grow"}, label(recipe.kind, recipe.asset)), save), h("div", {className: "edit"}, h("div", {className: "stage"}, canvas, h("div", {className: "row history"}, undo, redo), h("div", {className: "row over"}, hint, h("span", {className: "row"}, play, moves))), h("div", {}, tabs, panel)));
  canvas.addEventListener("pointerdown", () => { hint.hidden = true; }, {once: true}); const view = new View(canvas); view.onplain = () => say(t("이 기기에서 게임의 셰이더가 돌지 않아 간단한 음영으로 보여 줍니다.", "この端末ではゲームのシェーダーが動かないため、簡易表示にしました。", "The game's shaders do not run on this device, so a simple shading is shown."));
  const looks = Promise.all(LOOK_FILES.map(original)).then(files => { if (here === screen) view.setLook(new Look(view.gl, files)); }).catch(error => { console.error(error); view.onplain(error); }); let model, wearer, difference, body, head, face, loading = 0;

  const bodyModel = () => recipe.kind === "body" ? model : body, clips = {}; let actor, playing = !matchMedia("(prefers-reduced-motion: reduce)").matches, act = "idle", clock = 0, spare = 0, now = null, fade = null, wait = 0;
  /** The colours as they are now: on the pictures, and on the outline, which has its own. */
  const tinted = () => { view.setRules(recipe.colors); const change = {rules: recipe.colors.map(colorRule), images}; view.setLines(recipe.kind, model.meshes.map(mesh => outlines(mesh, change))); };
  /** All files of the character on one skeleton; the head hangs on the bone of the body. */
  function dress(first) {
    const rows = [["body", bodyModel(), recipe.kind === "body"], ["hair", recipe.kind === "hair" ? model : head, recipe.kind === "hair"], ["face", face, false]].filter(([, part]) => part);
    for (const [name, part, tint] of rows) if (first) view.setLayer(name, part.meshes, tint); else if (name !== "face") view.moveLayer(name, part.meshes.map(mesh => mesh.positions)); if (first) { view.forget(); if (face) face.shown = null; actor = new Actor(rows.map(([name, part]) => [name, part])); } else actor.renew(); move(0, first ? 1 : 12);
  }
  const cut = () => { model.meshes.forEach((mesh, i) => { if (recipe.hidden.length || mesh.whole) leaveOut(model, mesh, hiddenIn(recipe, i)); }); view.setTriangles(recipe.kind, model.meshes.map(mesh => mesh.parts)); };
  const clip = async name => new Motion(new Bundle(await original(name)));
  const start = key => { act = key; clock = 0; wait = 0; fade = now && {from: now, left: FADE}; };
  /** The next picture: ``by`` seconds later, with ``steps`` more sixtieths of a second for the cloth. */
  function move(by, steps = 0) {
    clock += by; spare += by * 60; const more = Math.min(6, Math.floor(spare)); spare -= Math.floor(spare); const rest = clips.idle, own = clips[act]; let shapes = new Map();
    if (act === "still" || !rest) { actor.still(); now = null; } else { let m;
      if (own && own !== rest && clock <= own.length) { m = own.muscles(clock); shapes = own.shapes(clock); } else { m = rest.muscles(0); shapes = rest.shapes(0); m[45] += .05 * Math.sin(clock * 1.7); if (own && own !== rest) { if (!wait) { wait = clock; fade = {from: now, left: FADE}; } else if (clock > wait + REST && playing) start(act); } } // Quiet breath between the motions.
      if (fade?.from) { const share = fade.left / FADE, from = fade.from; for (const at of [10, 17, 24]) { let same = 0; for (let i = at; i < at + 4; i++) same += m[i] * from[i]; if (same < 0) for (let i = at; i < at + 4; i++) m[i] = -m[i]; } m = m.map((value, i) => value + (from[i] - value) * share * share * (3 - 2 * share)); fade.left -= by; if (fade.left <= 0) fade = null; }
      now = m; actor.pose(m); }
    actor.finish(steps + more); const top = actor.facing("Head"); if (top) view.setHead(...top);
    if (face) { const key = JSON.stringify([...shapes]); if (key !== face.shown) { face.shown = key; view.moveLayer("face", face.meshes.map(mesh => face.mold(mesh, shapes))); } } for (const [name, {model: part}] of actor.parts) view.poseLayer(name, part.meshes.map(mesh => actor.matrices(name, mesh)));
  }
  const run = () => { play.textContent = playing ? "❚❚" : "▶\uFE0E"; play.ariaLabel = playing ? t("멈추기", "止める", "Pause") : t("움직이기", "動かす", "Play"); view.play(playing && actor ? by => move(by) : null); view.draw(); };
  play.onclick = () => { playing = !playing; run(); }; moves.onchange = guard(async () => { const key = moves.value; if (!MOTIONS[key]) return; if (!(key in clips) && key !== "still") clips[key] = await clip(`mot_dress_chr_cmn_${key}-${person.motion}_in`); if (here !== screen || moves.value !== key) return; start(key); if (!playing) { playing = true; run(); } });
  const beside = new Map(); // The other files of the character stay as they are while the outfit changes.
  const reshape = () => { if (!model) return; shape(model, recipe, wearer, difference); dress(false); };
  const textured = async (part, own) => { const jobs = [...new Set(part.materials.flatMap(material => Object.values(material.slots)))].filter(texture => texture?.block && (own || !view.textures.has(texture))); await Promise.all(jobs.map(async texture => { const pixels = own && images[texture.name] ? images[texture.name] : await pixelsOf(texture); if (here === screen) view.setTexture(texture, pixels, texture.width, texture.height); })); };
  async function load() {
    const turn = ++loading; save.disabled = true; hint.textContent = t("불러오는 중…", "読み込み中…", "Loading…"); const open = async name => new Model(new Bundle((await original(name)).slice())), maybe = name => { if (!beside.has(name)) beside.set(name, open(name).catch(() => { beside.delete(name); return null; })); return beside.get(name); };
    const [main, own, paint, other, skin] = await Promise.all([recipe.baked ? new Model(new Bundle(base.slice())) : open(file(recipe.donor ?? recipe.asset)), recipe.donor ? open(file(recipe.asset)) : null, recipe.paint ? open(file(recipe.paint)) : null,
      recipe.kind === "body" ? maybe(file(item.hair ?? person.id + "-base-00", "hair")) : maybe(file((catalog.bodies.find(row => row.character === person.id && row.hair === item.asset) ?? catalog.bodies.find(row => row.character === person.id)).asset, "body")), maybe(file(person.face, "face"))]);
    if (here !== screen || turn !== loading) return false; if (paint && !sameCut(main, paint)) throw new Error("editor_cut_differs");
    model = main; wearer = own; face = skin; if (recipe.kind === "body") head = other; else body = other; if (!bodyModel()) throw new Error("mod_original_missing"); body?.reset(); head?.reset(); face?.reset();
    if (paint) takePictures(model, paint);
    difference = await bodyFor(recipe, original, async pairs => work("compare", {donor: await original(file(recipe.donor)), original: await original(file(recipe.asset)), pairs})); if (here !== screen || turn !== loading) return false;
    clips.idle ??= person.rest ? await clip(`mot_all_chr_${person.id}_idle-001_pose`).catch(() => null) : null; if (here !== screen || turn !== loading) return false; view.play(null); shape(model, recipe, wearer, difference); dress(true); cut(); run(); tinted(); await looks; await textured(model, true); save.disabled = false; await Promise.all([head, body, face].map(part => part && textured(part, false))); if (turn === loading) hint.textContent = t("끌어서 돌리고 두 손가락으로 확대", "ドラッグで回転、2本指で拡大", "Drag to turn, pinch to zoom"); return true;
  }
  // Every state that the outfit was in: the recipe, the changed pictures and the model from a 3D file.
  const STEPS = 60, PICTURES = 12, past = []; let step = -1, pause;
  const present = () => ({recipe: JSON.stringify(recipe), images: {...images}, base}), alike = (a, b) => a.recipe === b.recipe && a.base === b.base && Object.keys({...a.images, ...b.images}).every(name => a.images[name] === b.images[name]);
  const steps = () => { undo.disabled = step <= 0 || save.disabled; redo.disabled = step >= past.length - 1 || save.disabled; dirty = !past.length || !alike(past[step], saved); }; let saved;
  /** Remembers the present state, unless it is the last one. The oldest go when there are too many or their pictures need much room. */
  function remember() { clearTimeout(pause); pause = null; const now = present(); if (step >= 0 && alike(past[step], now)) return steps(); past.splice(step + 1); past.push(now); while (past.length > STEPS || past.length > 2 && new Set(past.flatMap(row => [...Object.values(row.images), ...row.base ? [row.base] : []])).size > PICTURES) past.shift(); step = past.length - 1; saved ??= now; steps(); }
  /** A change was made; a slider that still moves becomes one step. */
  let held = false; const changed = () => { dirty = true; if (held) return; undo.disabled = false; clearTimeout(pause); pause = setTimeout(remember, 400); };
  const travel = by => guard(async () => { if (save.disabled || !model) return; if (pause) remember(); const to = past[step + by]; if (!to) return; const from = past[step], old = JSON.parse(from.recipe), next = JSON.parse(to.recipe); step += by; for (const key of Object.keys(recipe)) delete recipe[key]; Object.assign(recipe, next); images = {...to.images}; base = to.base;
    if (from.base !== to.base || ["donor", "paint", "baked"].some(key => old[key] !== next[key])) await load(); else { reshape(); cut(); for (const name of new Set([...Object.keys(from.images), ...Object.keys(to.images)])) if (from.images[name] !== to.images[name]) { const texture = [...model.textures.values()].find(row => row.name === name); if (texture) view.setTexture(texture, images[name] ?? await pixelsOf(texture), texture.width, texture.height); } tinted(); } steps(); draw(); });
  undo.onclick = travel(-1); redo.onclick = travel(1);
  shortcuts = event => { if (!document.contains(canvas) || !(event.ctrlKey || event.metaKey) || event.target?.type === "text") return; const key = event.key.toLowerCase(); if (key === "z" || key === "y") { event.preventDefault(); (key === "y" || event.shiftKey ? redo : undo).click(); } };
  /** Tries another outfit or another idol's colours, and returns to the former choice when it does not fit. */
  const swap = async change => { const before = {...recipe}, hidden = recipe.hidden; Object.assign(recipe, change); if ("donor" in change || "baked" in change) recipe.hidden = []; try { await load(); changed(); } catch (error) { for (const key of Object.keys(change)) recipe[key] = before[key]; recipe.hidden = hidden; await load().catch(() => {}); throw error; } finally { draw(); } };

  const slide = (text, value, [min, max, step], format, input) => { const output = h("output", {}, format(value)); return h("label", {className: "slide"}, h("span", {}, text), h("input", {type: "range", min, max, step, value, oninput: event => { const now = Number(event.target.value); output.textContent = format(now); changed(); input(now); }}), output); };
  const percent = value => (value > 0 ? "+" : "") + Math.round(value * 100) + "%", hex = color => "#" + color.map(v => v.toString(16).padStart(2, "0")).join(""), fromHex = text => [1, 3, 5].map(i => parseInt(text.slice(i, i + 2), 16));
  const NAMES = {chest: t("가슴둘레", "胸囲", "Chest"), waist: t("허리둘레", "ウエスト", "Waist"), hip: t("엉덩이둘레", "ヒップ", "Hips"), shoulder: t("어깨너비", "肩幅", "Shoulders"), upperArm: t("위팔 굵기", "上腕", "Upper arms"), lowerArm: t("아래팔 굵기", "前腕", "Forearms"), thigh: t("허벅지 굵기", "太もも", "Thighs"), calf: t("종아리 굵기", "ふくらはぎ", "Calves"), torso: t("상체 길이", "胴の長さ", "Torso length"), arm: t("팔 길이", "腕の長さ", "Arm length"), leg: t("다리 길이", "脚の長さ", "Leg length")};
  const PARTS = {skirt: t("치마", "スカート", "Skirt"), ribbon: t("리본", "リボン", "Ribbon"), hair: t("머리카락", "髪", "Hair"), sleeve: t("소매", "袖", "Sleeves"), coat: t("겉옷", "上着", "Coat"), shirt: t("상의 자락", "裾", "Hem"), tie: t("넥타이·스카프", "ネクタイ", "Tie"), tail: t("꼬리", "しっぽ", "Tail"), ear: t("귀", "耳", "Ears"), other: t("그 밖의 장식", "その他の飾り", "Other parts")};
  const BODY_PARTS = {neck: t("목 장식", "首の飾り", "Neck"), chest: t("가슴·등 장식", "胸・背中の飾り", "Chest and back"), waist: t("허리 장식", "腰の飾り", "Waist"), arm: t("팔 장식", "腕の飾り", "Arm"), hand: t("손 장식", "手の飾り", "Hand"), leg: t("다리 장식·양말", "脚の飾り・靴下", "Leg or sock"), foot: t("신발", "靴", "Shoe")};
  const dyed = color => { const node = h("span", {className: "swatch", ariaHidden: "true"}); node.style.background = hex(color); return node; };
  const nameFor = piece => { const name = nameOf(piece); return PARTS[name] ?? BODY_PARTS[name] ?? PARTS.other; };
  /** Takes the tapped piece away, or says why it stays. */
  function hide(x, y) {
    const found = view.hit(x, y); if (!found) return; if (found.layer !== recipe.kind) return say(recipe.kind === "body" ? t("이 모드에서는 의상만 고칩니다.", "このMODでは衣装だけを編集します。", "This mod changes the outfit only.") : t("이 모드에서는 머리만 고칩니다.", "このMODでは髪だけを編集します。", "This mod changes the hair only."));
    const mesh = model.meshes[found.mesh], pieces = piecesOf(model, mesh), place = pieces.of[found.triangle], piece = pieces.list[place]; if (!piece) return; if (piece.skin) return say(t("맨살은 뺄 수 없습니다.", "素肌は外せません。", "Skin cannot be taken away."));
    const ids = together(pieces, place).map(i => pieces.list[i].id), gone = [...new Set([...hiddenIn(recipe, found.mesh), ...ids])], places = pieces.list.flatMap((row, i) => gone.includes(row.id) ? [i] : []);
    if (recipe.kind === "body" && !dressed(model, mesh, places)) return say(t("몸통을 덮는 옷이라 뺄 수 없습니다. 이 아래에는 아무것도 만들어져 있지 않습니다.", "胴を覆う服なので外せません。この下には何も作られていません。", "This covers the trunk and cannot go. Nothing is modelled below it."));
    recipe.hidden = [...new Set([...recipe.hidden, ...ids.map(id => `${found.mesh}:${id}`)])]; cut(); changed(); draw(); say(t("뺐습니다: ", "外しました: ", "Taken away: ") + nameFor(piece) + (piece.joined ? ". " + t("이어져 있던 자리에 구멍이 보일 수 있습니다.", "つながっていた部分に穴が見えることがあります。", "A hole may show where it was joined.") : ""));
  }
  let frame;
  const elsewhere = options => { frame = [...page.children]; const mark = screen; pick({kind: recipe.kind, fixed: true, back: () => back(), ...options, done: row => { back(); return options.done(row); }}); function back() { page.replaceChildren(...frame); screen = mark; view.draw(); } };

  const TABS = {
    color: [t("색", "色", "Colour"), () => {
      const rows = recipe.colors.map((color, i) => h("section", {className: "card"}, h("div", {className: "row"}, h("span", {className: "swatch", ariaHidden: "true"}), h("span", {}, "→"), h("input", {type: "color", value: hex(color.to), ariaLabel: t("새 색", "新しい色", "New colour"), oninput: event => { color.to = fromHex(event.target.value); changed(); tinted(); }}), h("span", {className: "grow"}), h("button", {type: "button", className: "bad", onclick: () => { recipe.colors.splice(i, 1); changed(); tinted(); draw(); }}, t("지우기", "削除", "Remove"))),
        slide(t("범위", "範囲", "Range"), color.range, [.01, .3, .005], value => Math.round(value * 100), value => { color.range = value; tinted(); }))); rows.forEach((row, i) => { row.querySelector(".swatch").style.background = hex(recipe.colors[i].from); });
      const source = recipe.donor ?? recipe.asset, own = source.replace(/^[^-]+/, "");
      return [h("p", {}, t("모델에서 바꿀 색을 누른 다음 새 색을 고르세요.", "モデルの変えたい色をタップし、新しい色を選んでください。", "Tap a colour on the model, then choose a new one.")), recipe.colors.length >= 8 && h("p", {className: "soft"}, t("색은 8개까지 바꿀 수 있습니다.", "8色まで変更できます。", "Up to 8 colours can be changed.")), ...rows,
        recipe.kind === "body" && !recipe.baked && h("button", {type: "button", onclick: () => elsewhere({title: t("색을 가져올 아이돌", "色を使うアイドル", "Whose colours to use"), only: row => row.asset !== source && row.asset.replace(/^[^-]+/, "") === own, done: guard(row => swap({paint: row.asset}))})}, t("같은 의상의 다른 아이돌 색 쓰기", "同じ衣装の別のアイドルの色を使う", "Use another idol's colours of this outfit")),
        recipe.paint && h("p", {}, label("body", recipe.paint), " ", h("button", {type: "button", onclick: guard(() => swap({paint: undefined}))}, t("원래 색으로", "元の色に戻す", "Original colours")))]; }],
    picture: [t("그림", "画像", "Pictures"), () => [h("p", {}, t("옷의 그림을 PNG로 꺼내 그림 앱에서 고친 뒤 다시 넣을 수 있습니다.", "衣装の画像をPNGで取り出し、お絵かきアプリで編集して戻せます。", "Take the pictures of the outfit out as PNG, change them in a drawing app and put them back.")),
      ...pictures(model).flatMap(({key, base, shade}) => [[base, t("밝은 면", "明るい面", "Lit side")], [shade, t("그늘", "影", "Shade")]].filter(([texture]) => texture).map(([texture, side]) => h("section", {className: "card"}, h("strong", {}, `${key} · ${side}`), h("p", {className: "soft"}, `${texture.width}×${texture.height}` + (images[texture.name] ? " · " + t("바꿈", "変更済み", "changed") : "")), h("div", {className: "row"},
        h("button", {type: "button", onclick: guard(async () => { const pixels = images[texture.name] ?? await pixelsOf(texture), sheet = h("canvas", {width: texture.width, height: texture.height}); sheet.getContext("2d").putImageData(flip(pixels, texture.width, texture.height), 0, 0); await give(texture.name + ".png", null, await new Promise(done => sheet.toBlob(done, "image/png"))); })}, t("PNG로 꺼내기", "PNGで取り出す", "Export PNG")),
        h("button", {type: "button", onclick: guard(async () => { const file = await choose("image/png,image/*"); if (!file) return; images[texture.name] = (await readPicture(file, texture)).pixels; view.setTexture(texture, images[texture.name], texture.width, texture.height); tinted(); changed(); draw(); })}, t("PNG 넣기", "PNGを入れる", "Import PNG")),
        images[texture.name] && h("button", {type: "button", onclick: guard(async () => { delete images[texture.name]; view.setTexture(texture, await pixelsOf(texture), texture.width, texture.height); tinted(); changed(); draw(); })}, t("원래대로", "元に戻す", "Original"))))))]],
    cloth: [t("길이·흔들림", "長さ・揺れ", "Length and sway"), () => { const present = model.swings(), kinds = Object.keys(PARTS).filter(kind => present.has(kind)); if (!kinds.length) return [h("p", {}, t("이 모델에는 흔들리는 부분이 없습니다.", "揺れる部分がありません。", "Nothing on this model swings."))];
      return [h("p", {className: "soft"}, t("화면 아래에서 동작을 고르면 흔들림을 바로 볼 수 있습니다.", "画面の下で動作を選ぶと、揺れをすぐに確認できます。", "Choose a motion below the picture to see the parts sway.")), ...kinds.map(kind => { const swing = {soft: 0, range: 0, ...recipe.swing[kind]}, set = (key, value) => { swing[key] = value; recipe.swing[kind] = {...swing}; reshape(); };
        return h("section", {className: "card"}, h("strong", {}, PARTS[kind]), slide(t("길이", "長さ", "Length"), (recipe.length[kind] ?? 1) - 1, [-.5, .5, .01], percent, value => { recipe.length[kind] = 1 + value; reshape(); }), slide(t("흔들림", "揺れやすさ", "Sway"), swing.soft, [-1, 1, .05], percent, value => set("soft", value)), slide(t("움직이는 폭", "動く幅", "Reach"), swing.range, [-1, 1, .05], percent, value => set("range", value))); })]; }],
    measure: recipe.kind === "body" && [t("치수", "寸法", "Fit"), () => [h("p", {}, t(`옷이 몸에 맞지 않거나 겹칠 때 치수를 맞춥니다. 각각 ${LIMIT * 100}%까지 바꿀 수 있습니다.`, `衣装が体に合わないときに寸法を調整します。それぞれ${LIMIT * 100}%まで変更できます。`, `Adjust the measures when an outfit does not sit well. Each changes by up to ${LIMIT * 100}%.`)), h("section", {className: "card"}, ...Object.keys(MEASURES).map(key => slide(NAMES[key], recipe.measure[key] ?? 0, [-LIMIT, LIMIT, .005], value => (value > 0 ? "+" : "") + (value * 100).toFixed(1) + "%", value => { recipe.measure[key] = value; reshape(); }))), h("button", {type: "button", onclick: () => { recipe.measure = {}; changed(); reshape(); draw(); }}, t("치수 원래대로", "寸法を元に戻す", "Reset measures"))]],
    hide: [t("부위 숨기기", "部品を隠す", "Hide parts"), () => [h("p", {}, t("모델에서 뺄 부분을 누르세요. 위에 달린 단추 같은 것은 함께 빠집니다.", "モデルの外したい部分をタップしてください。付いているボタンなども一緒に外れます。", "Tap the part of the model that should go. Buttons and the like on it go with it.")),
      h("p", {className: "soft"}, t("겉옷이나 치마처럼 몸통을 덮는 옷은 뺄 수 없습니다. 게임 모델의 안쪽이 비어 있기 때문입니다.", "上着やスカートなど胴を覆う服は外せません。モデルの内側が作られていないためです。", "Clothes that cover the trunk, such as a jacket or a skirt, cannot go: nothing is modelled below them.")),
      ...recipe.hidden.map(name => { const [i, id] = name.split(":").map(Number), pieces = piecesOf(model, model.meshes[i]).list, place = pieces.findIndex(piece => piece.id === id), piece = pieces[place]; return !piece || piece.on !== null && recipe.hidden.includes(`${i}:${pieces[piece.on].id}`) ? null : h("section", {className: "card row"}, dyed(piece.texel), h("span", {className: "grow"}, nameFor(piece)), h("button", {type: "button", onclick: () => { const back = together(piecesOf(model, model.meshes[i]), place).map(k => `${i}:${pieces[k].id}`); recipe.hidden = recipe.hidden.filter(row => !back.includes(row)); cut(); changed(); draw(); }}, t("다시 보이기", "再表示", "Show again"))); }),
      recipe.hidden.length > 1 && h("button", {type: "button", onclick: () => { recipe.hidden = []; cut(); changed(); draw(); }}, t("모두 다시 보이기", "すべて再表示", "Show all again"))]],
    model: [t("3D 파일", "3Dファイル", "3D file"), () => [h("p", {}, t("블렌더 같은 3D 프로그램에서 모양을 고칠 수 있습니다. 지금까지 고친 것이 모두 들어간 모델을 꺼냅니다.", "Blenderなどの3Dソフトで形を編集できます。これまでの編集をすべて含むモデルを取り出します。", "Change the shape in a 3D program such as Blender. The file holds the model with all edits so far.")),
      h("section", {className: "card"}, h("div", {className: "row"}, h("button", {type: "button", onclick: busy(() => takeOut("glb"))}, t("GLB로 꺼내기", "GLBで取り出す", "Export GLB")), h("button", {type: "button", onclick: busy(() => takeOut("fbx"))}, t("FBX로 꺼내기", "FBXで取り出す", "Export FBX")), h("button", {type: "button", className: "main", onclick: guard(async () => { const file = await choose(""); if (file && here === screen) await busy(() => putIn(file))(); })}, t("3D 파일 넣기", "3Dファイルを入れる", "Import a 3D file"))),
        h("p", {className: "soft"}, t("GLB와 바이너리 FBX를 넣을 수 있습니다. 뼈와 재질의 이름은 그대로 두세요. 점은 65,000개까지 됩니다. 뼈에 붙이지 않은 새 부분은 가장 가까운 옷을 따라 움직입니다.", "GLBとバイナリFBXを入れられます。ボーンとマテリアルの名前は変えないでください。頂点は65,000個まで。ボーンに付けていない新しい部分は、一番近い服に合わせて動きます。", "GLB and binary FBX files can be imported. Keep the names of bones and materials. Up to 65,000 points. New parts without bones move with the nearest cloth."))),
      recipe.baked && h("p", {}, t("이 모델은 3D 파일에서 왔습니다.", "このモデルは3Dファイルのものです。", "This model comes from a 3D file."), " ", h("button", {type: "button", onclick: guard(() => { images = {}; return swap({baked: undefined, colors: []}); })}, t("원래 모델로", "元のモデルに戻す", "Original model")))]],
    other: [recipe.kind === "body" ? t("다른 옷", "別の衣装", "Other outfit") : t("다른 머리", "別の髪型", "Other hair"), () => [h("p", {}, recipe.kind === "body" ? t("이 의상 자리에 다른 아이돌의 옷을 넣습니다. 입는 사람의 체형에 자동으로 맞춥니다.", "この衣装の代わりに別のアイドルの服を入れます。着る人の体型に自動で合わせます。", "Put another idol's outfit in place of this one. It is fitted to the wearer automatically.") : t("이 머리 자리에 다른 머리를 넣습니다.", "この髪型の代わりに別の髪型を入れます。", "Put another hairstyle in place of this one.")),
      recipe.donor && h("p", {}, h("strong", {}, label(recipe.kind, recipe.donor))), recipe.donor && recipe.kind === "body" && itemOf("body", recipe.donor)?.character !== person.id && h("p", {className: "soft"}, difference ? t("가슴·허리·엉덩이·다리의 둘레는 두 사람이 똑같이 가진 의상에서 재어 맞췄습니다.", "胸・ウエスト・ヒップ・脚の太さは、二人が同じ形で持つ衣装から測って合わせました。", "Chest, waist, hips and legs were measured on outfits that both own in the same cut.") : t("두 사람이 똑같이 가진 의상이 없어 뼈대에만 맞췄습니다. 둘레는 치수에서 맞추세요.", "二人が同じ形で持つ衣装がないため、骨格にだけ合わせました。太さは寸法で調整してください。", "The two own no outfit in the same cut, so it is fitted to the bones only. Use the Fit tab for the rest.")), h("div", {className: "row"}, h("button", {type: "button", onclick: () => elsewhere({title: t("넣을 옷 고르기", "入れる衣装を選ぶ", "Choose what to put on"), only: row => row.asset !== recipe.asset, done: guard(row => { images = {}; return swap({donor: row.asset, paint: undefined, colors: [], baked: undefined}); })})}, t("고르기", "選ぶ", "Choose")), recipe.donor && h("button", {type: "button", onclick: guard(() => { images = {}; return swap({donor: undefined, paint: undefined, colors: []}); })}, t("원래대로", "元に戻す", "Back to the original")))]],
  };
  /** One long step at a time, with a word about it on the picture. */
  const busy = action => guard(async () => { if (save.disabled) return; const word = hint.textContent, gone = hint.hidden; held = save.disabled = leave.disabled = true; hint.hidden = false; hint.textContent = t("처리하는 중…", "処理中…", "Working…"); try { await action(); } finally { held = save.disabled = leave.disabled = false; hint.textContent = word; hint.hidden = gone; remember(); } });
  async function takeOut(format) {
    const [[name, raw]] = await finish(), file = await work("exportModel", {raw, name, format}); await give(`${name}.${format}`, null, new Blob([file], {type: format === "glb" ? "model/gltf-binary" : "application/octet-stream"}));
  }
  async function putIn(file) {
    if (file.size > 96 * 1024 * 1024) throw new Error("mod_size_limit"); const [[, raw]] = await finish(), found = await work("importModel", {raw, file: new Uint8Array(await file.arrayBuffer())}), old = base, before = images;
    base = found.raw; images = {}; try { await swap({baked: true, donor: undefined, paint: undefined, colors: [], measure: {}, length: {}, swing: {}, hidden: []}); } catch (error) { base = old; images = before; throw error; }
    for (const {texture: name, data, type} of found.pictures) { const texture = [...model.textures.values()].find(row => row.name === name), {pixels, alpha} = await readPicture(new Blob([data], {type}), texture), now = await pixelsOf(texture); let changed = false; for (let i = 0; i < pixels.length; i += 4) { if (!alpha) pixels[i + 3] = now[i + 3]; if (!changed && [0, 1, 2, 3].some(k => Math.abs(pixels[i + k] - now[i + k]) > 2)) changed = true; } if (!changed) continue;
      images[name] = pixels; view.setTexture(texture, pixels, texture.width, texture.height); const shade = pictures(model).find(row => row.base === texture)?.shade; if (shade) { images[shade.name] = await work("reshade", {next: pixels, base: now, shade: await pixelsOf(shade), size: {width: texture.width, height: texture.height}, own: {width: shade.width, height: shade.height}}); view.setTexture(shade, images[shade.name], shade.width, shade.height); } }
    tinted(); draw(); const strange = [...found.unknown.bones, ...found.unknown.materials]; say(t(`넣었습니다. 점 ${found.points.toLocaleString()}개, 삼각형 ${found.triangles.toLocaleString()}개입니다.`, `入れました。頂点${found.points.toLocaleString()}個、三角形${found.triangles.toLocaleString()}個です。`, `Done: ${found.points.toLocaleString()} points, ${found.triangles.toLocaleString()} triangles.`) + (strange.length ? " " + t("이 의상에 없는 이름이 있어 가장 비슷한 곳에 붙였습니다: ", "この衣装にない名前は近いものに付けました: ", "Names that this outfit does not have were matched to the nearest: ") + strange.slice(0, 5).join(", ") : ""));
  }

  let tab = "color"; const draw = () => { if (!model) return; const focus = document.activeElement?.dataset?.tab; tabs.replaceChildren(...Object.entries(TABS).filter(([, row]) => row).map(([key, [text]]) => h("button", {type: "button", role: "tab", "data-tab": key, ariaSelected: String(key === tab), onclick: () => { tab = key; draw(); }}, text))); panel.replaceChildren(...TABS[tab][1]().filter(Boolean)); if (focus) tabs.querySelector(`[data-tab=${focus}]`)?.focus(); };
  view.ontap = (x, y) => { if (tab === "hide" && model) return hide(x, y); if (tab !== "color" || !model || recipe.colors.length >= 8) return; const color = view.pick(x, y); if (!color) return; recipe.colors.push({from: color, to: color, range: .06}); tinted(); changed(); draw(); panel.querySelector("section:last-of-type input[type=color]")?.focus(); };

  /** The picture for the lists of the game, drawn from the model as it is now; null when nothing is left to draw. */
  function drawIcon() {
    const layers = recipe.kind === "body" ? ["body"] : ["hair", "face"]; actor.hang(recipe.kind === "body" ? .75 : 0); actor.finish(30); for (const [name, {model: part}] of actor.parts) view.poseLayer(name, part.meshes.map(mesh => actor.matrices(name, mesh))); view.setHead(...actor.facing("Head") ?? []);
    try { if (recipe.kind === "body") view.setTriangles("body", model.meshes.map(mesh => clothOnly(model, mesh))); const edge = ICON * 4, large = view.shot(layers, edge, .05, boxOf); return large && {size: ICON, pixels: sticker(large, edge)}; } finally { cut(); move(0, 12); }
  }
  /** The present picture with the present colours, as the file gets it without a new one. */
  async function oldIcon() { const name = Object.entries(neededFiles(recipe)).filter(([key]) => /thumb/i.test(key)).pop()[1], {pixels, width, height} = await work("thumb", {raw: (await original(name)).slice()}); if (recipe.colors.length) recolor(pixels, pixels, recipe.colors.map(colorRule)); return flip(pixels, width, height); }
  /** Whether the outfit no longer looks like its picture. */
  const reshaped = () => !!(recipe.baked || recipe.hidden.length || Object.keys(images).length || Object.values(recipe.length).some(value => Math.abs(value - 1) > .05));
  save.onclick = () => { if (pause) remember(); undo.disabled = redo.disabled = true; let icon = null; const picture = h("canvas", {width: ICON, height: ICON, className: "icon", role: "img", ariaLabel: t("게임 목록의 그림", "ゲームの一覧の画像", "Picture in the lists of the game")}), choices = h("div", {className: "chips"}), kinds = [["new", t("지금 모습으로 그리기", "今の見た目で描く", "Draw it as it is now")], ["old", t("원래 그림", "元の画像", "Original picture")]];
    const sketch = guard(async kind => { choices.replaceChildren(...kinds.map(([key, text]) => h("button", {type: "button", ariaPressed: String(key === kind), onclick: () => { recipe.icon = key; sketch(key); }}, text))); const pen = picture.getContext("2d"); icon = kind === "new" ? drawIcon() : null; const data = icon ? new ImageData(icon.pixels, icon.size, icon.size) : await oldIcon(); picture.width = data.width; picture.height = data.height; pen.putImageData(data, 0, 0); });
    const name = h("input", {type: "text", maxLength: 80, value: mod?.name ?? label(recipe.kind, recipe.asset), ariaLabel: t("모드 이름", "MODの名前", "Name of the mod")}), bar = h("progress", {max: 1, value: 0, hidden: true}), go = h("button", {type: "button", className: "main"}, t("저장하고 켜기", "保存してオンにする", "Save and turn on"));
    tab = null; tabs.replaceChildren(); panel.replaceChildren(h("section", {className: "card"}, h("p", {}, t("모드 이름", "MODの名前", "Name of the mod")), name, item.thumb && h("p", {}, t("게임 목록의 그림", "ゲームの一覧の画像", "Picture in the lists of the game")), item.thumb && h("div", {className: "row"}, picture, choices), bar, h("div", {className: "row"}, go, h("button", {type: "button", onclick: () => { tab = "color"; steps(); draw(); }}, t("더 고치기", "編集を続ける", "Keep editing"))))); if (item.thumb) sketch(recipe.icon ?? (reshaped() ? "new" : "old"));
    go.onclick = guard(async () => { go.disabled = save.disabled = leave.disabled = true; bar.hidden = false; try { const objects = await finish(share => { bar.value = share; }, icon), note = objects.note; await send("add", pack(name.value.trim() || recipe.asset, objects, note)); if (mod) await send("remove", {id: mod.id}); dirty = false; home(); say(t("저장했습니다. 다시 시작하면 게임에 나옵니다.", "保存しました。再起動するとゲームに反映されます。", "Saved. It appears in the game after a restart.")); } finally { go.disabled = save.disabled = leave.disabled = false; } }); };
  async function finish(progress, icon) {
    const files = {}; for (const [key, name] of Object.entries(neededFiles(recipe))) files[key] = recipe.baked && key === "original" ? base.slice() : await original(name).then(raw => raw.slice()).catch(error => { if (/thumb/i.test(key)) return undefined; throw error; }); // An outfit without a picture stays without one.
    const objects = await work("build", {recipe, files, images, platform: state.platform, body: difference, icon}, progress), note = {...recipe, donor: recipe.donor, paint: recipe.paint}; if (Object.keys(images).length) { note.images = [...model.textures.values()].filter(texture => texture.block && /_(col|sdw|col_alp)$/.test(texture.name)).map(texture => texture.name); note.colors = []; note.paint = undefined; }
    objects.note = JSON.parse(JSON.stringify(recipe.baked ? {v: 1, kind: recipe.kind, asset: recipe.asset, baked: true, icon: recipe.icon} : note)); return objects; // A model from a 3D program is kept as the finished file.
  }
  await load(); draw(); remember(); Object.assign(window, {editorView: view});
}

async function start() {
  try { state = await (await ask("")).json(); if (!language) language = state.language; document.documentElement.lang = language; document.title = t("의상 모드", "衣装MOD", "Outfit mods"); show(h("p", {}, t("의상 목록을 읽는 중…", "衣装の一覧を読み込み中…", "Reading the outfits…"))); catalog = await (await ask("catalog")).json(); home(); }
  catch (error) { console.error(error); show(h("section", {className: "card"}, h("p", {}, explain(error)), h("button", {type: "button", onclick: start}, t("다시 시도", "再試行", "Try again")))); }
}
start();
