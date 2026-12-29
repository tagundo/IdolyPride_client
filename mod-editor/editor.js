// SPDX-License-Identifier: AGPL-3.0-or-later
// The page: the list of mods, the choice of an outfit, and the editor.
import {Bundle} from "./bundle.js";
import {limitOf} from "./figure.js";
import {GROUPS, SIZE, hasGroup, ownBones, resize} from "./bones.js";
import {MEASURES, Model, SWAY, TUNE, colorRule, outlines, pictures, recolor, sameCut, shape, swaysOf, takePictures} from "./model.js";
import {LOOK_FILES, Look} from "./look.js";
import {bodyFor} from "./body.js";
import {Actor, Motion} from "./motion.js";
import {decodePng} from "./png.js";
import {View} from "./view.js";
import {ICON, boxOf, clothOnly, sticker} from "./icon.js";
import {apply, area, goneIn, island, mirrored, piece as pieceAt, screenOf, fromText, sizeOf, toText, under, wider, withoutParts} from "./cut.js";
import {askOf} from "./even.js";
import {PLACE, nextNumber, numberOf, prepare, preview} from "./graft.js";
import {fileName, neededFiles} from "./worker.js";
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
  graft_empty: t("먼저 옮길 부분을 고르세요.", "先に移す部分を選んでください。", "Choose the part to bring first."), graft_material: t("이 부분의 재질은 옮길 수 없습니다.", "この部分の材質は移せません。", "The material of this part cannot be brought over."),
  model_mesh_unsupported: t("이 모델의 형식은 아직 고칠 수 없습니다.", "このモデル形式はまだ編集できません。", "This model format cannot be edited yet."), webgl_unavailable: t("이 기기의 웹 화면이 3D 보기를 지원하지 않습니다. iOS는 15 이상이 필요합니다.", "この端末は3D表示に対応していません。iOSは15以上が必要です。", "This device cannot show the 3D view. iOS 15 or later is needed.")});
const explain = error => ERRORS()[error?.message] ?? t("처리하지 못했습니다", "処理できませんでした", "It did not work") + ` (${error?.message ?? error})`;
const guard = action => async (...rest) => { try { return await action(...rest); } catch (error) { console.error(error); say((error?.file ? error.file + ": " : "") + explain(error)); } };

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
/** Asks for a file. The input has to be in the page: the web view of iOS forgets one that is not, and then no choice ever arrives.
 *  Older web views do not tell when nothing was chosen: never wait for it with locked buttons. */
let asked; const choose = (accept, multiple = false) => new Promise(done => { asked?.remove(); const input = asked = h("input", {type: "file", accept, multiple, hidden: true}), end = file => { input.remove(); done(file); }; input.onchange = () => end(multiple && input.files.length ? [...input.files] : input.files[0] ?? null); input.oncancel = () => end(null); document.body.append(input); input.click(); });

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
// What the game knows of the last change. The server applies it at once; the game fetches it by itself.
const again = () => t("그래도 바뀌지 않으면 앱을 완전히 닫았다가 다시 열어 주세요.", "それでも変わらないときは、アプリを完全に閉じて開き直してください。", "If nothing changes, close the app completely and open it again.");
const CARDS = {
  restart: () => [t("다시 시작하면 적용됩니다", "再起動すると反映されます", "Restart to apply"), t("앱을 완전히 닫았다가 다시 열고 게임을 시작해 주세요.", "アプリを完全に閉じて開き直し、ゲームを開始してください。", "Close the app completely, open it again and start the game.")],
  waiting: () => [t("게임을 시작하면 적용됩니다", "ゲームを開始すると反映されます", "It is applied when the game starts"), t("앱을 닫을 필요는 없습니다.", "アプリを閉じる必要はありません。", "There is no need to close the app."), again()],
  sent: () => [t("게임으로 돌아가면 적용됩니다", "ゲームに戻ると反映されます", "Go back to the game to apply it"), t("이미 화면에 나와 있는 의상은 그 화면을 나갔다가 다시 들어가면 바뀝니다.", "すでに表示中の衣装は、その画面を出て入り直すと変わります。", "An outfit that is on the screen already changes when you leave that screen and open it again."), again()],
  done: () => [t("게임에 적용했습니다", "ゲームに反映しました", "Applied to the game"), t("이미 화면에 나와 있는 의상은 그 화면을 나갔다가 다시 들어가면 바뀝니다.", "すでに表示中の衣装は、その画面を出て入り直すと変わります。", "An outfit that is on the screen already changes when you leave that screen and open it again.")]};
const cardOf = () => state.restart ? "restart" : state.live in CARDS ? state.live : null;
function liveCard() {
  const node = h("section", {className: "card", role: "status"}), here = screen + 1; let shown; // The next screen shows it.
  const draw = () => { const key = cardOf(); if (key === shown) return; shown = key; node.hidden = !key; node.classList.toggle("warn", key === "restart"); if (key) { const [title, ...lines] = CARDS[key](); node.replaceChildren(h("strong", {}, title), ...lines.map((text, i) => h("p", {className: i ? "soft" : ""}, text))); } };
  const look = async () => { if (screen !== here) return; if (!document.hidden && ["waiting", "sent"].includes(cardOf())) { try { const next = await (await ask("")).json(); if (screen !== here) return; Object.assign(state, {live: next.live, restart: next.restart}); draw(); } catch { /* The next look tells. */ } } setTimeout(look, 2000); };
  draw(); setTimeout(look, 2000); return node;
}
const VIEWING = () => t("새로 추가한 의상과 머리는 감상 모드에서만 나옵니다.", "追加した衣装と髪型は鑑賞モードだけに出ます。", "Added outfits and hairs appear in the viewing mode only.");
let picking = false; const picked = new Set(); // Several mods at once: on, off, delete, or one ZIP that keeps them all.
function home() {
  for (const id of [...picked]) if (!state.mods.some(mod => mod.id === id)) picked.delete(id); if (!state.mods.length) picking = false;
  const rows = state.mods.map(mod => { const note = mod.note ?? {}, usable = mod.platform === state.platform;
    const what = note.asset ? label(note.kind, note.asset) : mod.objects.map(row => row.name).join(", "), beside = note.beside && (note.kind === "hair" ? t("새 머리", "新しい髪型", "New hair") : t("새 의상", "新しい衣装", "New outfit")), remove = h("button", {className: "bad", type: "button"}, t("삭제", "削除", "Delete"));
    remove.onclick = guard(async () => { if (remove.dataset.sure) { await send("remove", {id: mod.id}); home(); } else { remove.dataset.sure = "1"; remove.textContent = t("정말 삭제", "本当に削除", "Really delete"); setTimeout(() => { delete remove.dataset.sure; remove.textContent = t("삭제", "削除", "Delete"); }, 4000); } });
    return h("article", {className: "card"}, h("div", {className: "row"}, h("div", {className: "grow"}, h("strong", {}, mod.name), h("p", {className: "soft"}, beside ? `${beside} · ${what}` : what), beside && usable && !state.beside && h("p", {className: "soft"}, VIEWING()), !usable && h("p", {className: "soft"}, t("다른 종류의 기기용입니다.", "別の種類の端末用です。", "Made for the other kind of device."))),
      picking ? h("input", {type: "checkbox", checked: picked.has(mod.id), ariaLabel: t("고르기", "選ぶ", "Select") + ": " + mod.name, onchange: event => { if (event.target.checked) picked.add(mod.id); else picked.delete(mod.id); home(); }})
        : h("input", {type: "checkbox", className: "switch", checked: mod.enabled && usable, disabled: !usable, ariaLabel: t("켜기", "オン", "On") + ": " + mod.name, onchange: guard(async event => { try { await send("enable", {id: mod.id, enabled: event.target.checked}); } finally { home(); } })})),
      !picking && h("div", {className: "row"}, note.asset && usable && h("button", {type: "button", onclick: guard(() => reopen(mod))}, t("고치기", "編集", "Edit")), note.asset && usable && h("button", {type: "button", onclick: () => clone(mod)}, t("다른 아이돌에게도", "ほかのアイドルにも", "To other idols")), note.colors?.length > 0 && usable && h("button", {type: "button", onclick: () => spread(mod)}, t("다른 의상도 같은 색으로", "ほかの衣装も同じ色に", "Same colours on others")), h("button", {type: "button", onclick: guard(() => give(mod.name.replace(/[\\/:*?"<>|]+/g, "_") + ".zip", "export/" + mod.id))}, t("ZIP으로 내보내기", "ZIPで書き出す", "Export as ZIP")), remove)); });
  show(h("header", {className: "row"}, h("h1", {className: "grow"}, t("의상 모드", "衣装MOD", "Outfit mods")), state.mods.length > 0 && h("button", {type: "button", ariaPressed: String(picking), onclick: () => { picking = !picking; picked.clear(); home(); }}, picking ? t("고르기 끝내기", "選ぶのをやめる", "Done") : t("여러 개 고르기", "まとめて選ぶ", "Select several"))), liveCard(),
    h("p", {className: "soft"}, t("이 기기의 게임에만 적용됩니다. 원본은 바뀌지 않아서 끄거나 지우면 원래 의상으로 돌아옵니다.", "この端末のゲームだけに反映されます。元データは変わらないので、オフや削除で元の衣装に戻ります。", "Mods apply to the game on this device only. The originals stay as they are: turn a mod off or delete it to get them back.")),
    picking ? several() : h("div", {className: "row"}, h("button", {type: "button", className: "main", onclick: guard(() => pick({kind: "body"}))}, t("새로 만들기", "新しく作る", "Make a new one")), h("button", {type: "button", onclick: guard(install)}, t("ZIP 가져오기", "ZIPを読み込む", "Import a ZIP"))),
    rows.length ? rows : h("section", {className: "card"}, t("아직 모드가 없습니다.", "まだMODがありません。", "There are no mods yet.")));
}

/** What to do with the mods that are picked: on, off, one ZIP that keeps them all, or away. */
function several() {
  const mine = () => state.mods.filter(mod => picked.has(mod.id)), many = picked.size;
  const all = h("button", {type: "button", onclick: () => { const add = state.mods.some(mod => !picked.has(mod.id)); for (const mod of state.mods) if (add) picked.add(mod.id); else picked.delete(mod.id); home(); }}, t("모두", "すべて", "Every one"));
  const turn = enabled => guard(async () => { const rows = mine().filter(mod => mod.platform === state.platform); for (const [i, mod] of rows.entries()) { say(`${i + 1}/${rows.length} · ${mod.name}`); await send("enable", {id: mod.id, enabled}); } home(); say(enabled ? t(`모드 ${rows.length}개를 켰습니다.`, `MODを${rows.length}個オンにしました。`, `${rows.length} mods are on.`) : t(`모드 ${rows.length}개를 껐습니다.`, `MODを${rows.length}個オフにしました。`, `${rows.length} mods are off.`)); });
  const keep = h("button", {type: "button", disabled: !many, onclick: guard(() => give(t(`의상 모드 ${many}개.zip`, `衣装MOD ${many}個.zip`, `${many} outfit mods.zip`), "backup/" + mine().map(mod => mod.id).join(",")))}, t("ZIP으로 백업", "ZIPでバックアップ", "Keep as one ZIP"));
  const remove = h("button", {className: "bad", type: "button", disabled: !many}, t("삭제", "削除", "Delete"));
  remove.onclick = guard(async () => { if (!remove.dataset.sure) { remove.dataset.sure = "1"; remove.textContent = t(`${many}개 정말 삭제`, `${many}個を本当に削除`, `Really delete ${many}`); setTimeout(() => { delete remove.dataset.sure; remove.textContent = t("삭제", "削除", "Delete"); }, 4000); return; }
    const rows = mine(); for (const [i, mod] of rows.entries()) { say(`${i + 1}/${rows.length} · ${mod.name}`); await send("remove", {id: mod.id}); } picked.clear(); home(); say(t(`모드 ${rows.length}개를 지웠습니다.`, `MODを${rows.length}個削除しました。`, `${rows.length} mods were deleted.`)); });
  return h("section", {className: "card"}, h("p", {}, many ? t(`${many}개 골랐습니다.`, `${many}個選びました。`, `${many} picked.`) : t("켜고 끄거나, 한 번에 지우거나, ZIP 하나로 백업할 모드를 고르세요. 백업한 ZIP은 ‘ZIP 가져오기’로 그대로 되돌립니다.", "オン・オフ、まとめて削除、ZIP一つでバックアップするMODを選んでください。バックアップしたZIPは「ZIPを読み込む」でそのまま戻せます。", "Pick the mods to turn on or off, to delete together, or to keep as one ZIP. Import that ZIP to get them all back.")),
    h("div", {className: "row"}, all, h("button", {type: "button", disabled: !many, onclick: turn(true)}, t("켜기", "オン", "On")), h("button", {type: "button", disabled: !many, onclick: turn(false)}, t("끄기", "オフ", "Off")), keep, remove));
}
async function install() {
  const chosen = await choose(".zip,application/zip", true); if (!chosen) return; let failed, added = 0;
  for (const [i, file] of chosen.entries()) { if (chosen.length > 1) say(`${i + 1}/${chosen.length} · ${file.name}`); try { added += await unpackMod(new Uint8Array(await file.arrayBuffer())); } catch (error) { console.error(error); failed ??= [file, error]; } }
  home(); if (failed) throw chosen.length > 1 ? Object.assign(new Error(failed[1].message), {file: failed[0].name}) : failed[1]; say(added > 1 ? t(`모드 ${added}개를 넣었습니다.`, `MODを${added}個追加しました。`, `${added} mods were added.`) : t("모드를 넣었습니다.", "MODを追加しました。", "The mod was added."));
}
/** One mod, or a ZIP that keeps several of them. Returns how many went in. */
async function unpackMod(raw, inside = false) {
  const files = await readZip(raw), head = files.get("mod.json");
  if (!head && !inside) { const rows = [...files].filter(([name]) => /\.zip$/i.test(name)); if (!rows.length) throw new Error("mod_invalid");
    let added = 0; for (const [i, [name, bytes]] of rows.entries()) { say(`${i + 1}/${rows.length} · ${name}`); added += await unpackMod(bytes, true); } return added; }
  if (!head) throw new Error("mod_invalid");
  let row; try { row = JSON.parse(new TextDecoder().decode(head)); } catch { throw new Error("mod_invalid"); } if (row?.format !== "idoly-mod" || !Array.isArray(row.objects)) throw new Error("mod_invalid");
  let objects = row.objects.map(name => [name, files.get(name + ".bundle")]); if (objects.some(([, raw]) => !raw)) throw new Error("mod_invalid"); if (row.platform !== state.platform) { say(t("이 기기용으로 바꾸는 중입니다.", "この端末用に変換しています。", "Converting for this device.")); objects = await work("convert", {files: objects.map(([name, raw]) => [name, raw.slice()]), platform: state.platform}); }
  await send("add", pack(row.name, objects, row.note)); return 1;
}
const pack = (name, objects, note) => writeZip(new Map([["mod.json", new TextEncoder().encode(JSON.stringify({format: "idoly-mod", version: 1, name, platform: state.platform, objects: objects.map(([file]) => file), note}))], ...objects.map(([file, raw]) => [file + ".bundle", raw])]));

// ---- The choice of an outfit ----
let lastPerson;
function pick({kind, title, person = lastPerson ?? catalog.characters[0].id, fixed = false, done, back = home, only, chosen, foot}) {
  let shown = kind; const grid = h("div", {className: "grid"}), chips = h("div", {className: "chips"}), kinds = h("div", {className: "chips"});
  const fill = () => { lastPerson = person; [...chips.children].forEach(node => node.setAttribute("aria-pressed", node.dataset.id === person)); [...kinds.children].forEach(node => node.setAttribute("aria-pressed", node.dataset.kind === shown));
    const rows = (shown === "body" ? catalog.bodies : catalog.hairs).filter(row => row.character === person && (!only || only(row)));
    grid.replaceChildren(...rows.map(row => h("button", {type: "button", ...chosen && {ariaPressed: String(chosen.has(row.asset))}, onclick: guard(() => done ? done(row) : edit({recipe: {v: 1, kind: shown, asset: row.asset}}))}, row.thumb ? thumb(shown, row.asset) : h("canvas", {width: 1, height: 1}), h("span", {}, row.name)))); if (!rows.length) grid.replaceChildren(h("p", {}, t("맞는 것이 없습니다.", "該当するものがありません。", "Nothing fits."))); };
  const people = catalog.characters.filter(row => !only || (kind === "body" ? catalog.bodies : catalog.hairs).some(item => item.character === row.id && only(item))); if (!people.some(row => row.id === person) && people.length) person = people[0].id;
  chips.append(...people.map(row => h("button", {type: "button", onclick: () => { person = row.id; fill(); }, "data-id": row.id}, row.name))); if (!fixed && !done) kinds.append(...[["body", t("의상", "衣装", "Outfits")], ["hair", t("머리", "髪型", "Hair")]].map(([key, text]) => h("button", {type: "button", "data-kind": key, onclick: () => { shown = key; fill(); }}, text)));
  show(h("header", {className: "row"}, h("button", {type: "button", onclick: back}, t("← 뒤로", "← 戻る", "← Back")), h("h1", {className: "grow"}, title ?? t("고칠 의상 고르기", "編集する衣装を選ぶ", "Choose what to change"))), kinds.children.length > 0 && kinds, foot, chips, grid); fill(); return fill;
}

/** The colours of a mod on further outfits, each as a mod of its own. */
function spread(mod) {
  const {kind, asset, colors, beside} = mod.note, chosen = new Set(), family = asset.replace(/^[^-]+/, ""), rows = kind === "body" ? catalog.bodies : catalog.hairs, others = rows.filter(row => row.asset !== asset && row.asset.replace(/^[^-]+/, "") === family);
  const go = h("button", {type: "button", className: "main"}), bar = h("progress", {max: 1, value: 0, hidden: true}), told = h("p", {className: "soft", role: "status"}), all = h("button", {type: "button", onclick: () => { const add = others.some(row => !chosen.has(row.asset)); for (const row of others) if (add) chosen.add(row.asset); else chosen.delete(row.asset); update(); }}, t("같은 의상의 아이돌 모두", "同じ衣装のアイドル全員", "Every idol of this outfit"));
  const update = () => { fill(); go.disabled = !chosen.size; go.textContent = t(`${chosen.size}벌 만들기`, `${chosen.size}着を作る`, `Make ${chosen.size}`); };
  const foot = h("section", {className: "card"}, h("p", {}, t(`‘${mod.name}’의 색을 고른 의상에도 적용합니다. 의상마다 모드가 하나씩 생깁니다.`, `「${mod.name}」の色を、選んだ衣装にも使います。衣装ごとにMODが一つできます。`, `Puts the colours of “${mod.name}” on the outfits you choose. Each becomes a mod of its own.`)), others.length > 0 && h("div", {className: "row"}, all), bar, told, h("div", {className: "row"}, go));
  const fill = pick({kind, fixed: true, title: t("같은 색으로 바꿀 의상", "同じ色にする衣装", "Outfits for these colours"), only: row => row.asset !== asset, chosen, foot, done: row => { if (go.dataset.busy) return; if (!chosen.delete(row.asset)) chosen.add(row.asset); update(); }}), here = screen; update();
  go.onclick = guard(async () => { const list = [...chosen], plain = []; let made = 0, failed; go.dataset.busy = "1"; go.disabled = all.disabled = true; bar.hidden = false;
    for (const [i, own] of list.entries()) { if (screen !== here) break; told.textContent = `${i + 1}/${list.length} · ${label(kind, own)}`; bar.value = i / list.length;
      try { const recipe = {v: 1, kind, asset: own, colors: colors.map(color => ({...color})), ...beside && {beside: newMark()}}, files = await filesOf(recipe); if (await work("touched", {raw: files.original.slice(), colors}) < .001) { plain.push(own); continue; }
        const objects = await work("build", {recipe, files, images: {}, platform: state.platform, bodies: {}}, share => { bar.value = (i + share) / list.length; }); await send("add", pack(`${label(kind, own)} (${mod.name})`.slice(0, 80), objects, recipe)); made++; } catch (error) { console.error(error); failed ??= error; } }
    if (screen === here) home(); if (failed) throw failed; say(t(`모드 ${made}개를 만들었습니다.`, `MODを${made}個作りました。`, `${made} mods were made.`) + (plain.length ? " " + t(`바꿀 색이 없는 의상 ${plain.length}벌은 건너뛰었습니다.`, `変える色がない衣装${plain.length}着は作りませんでした。`, `${plain.length} outfits have none of these colours and were left out.`) : "")); });
}
/** The whole of a mod on further idols, each as a mod of its own: the outfit it wears, the parts on it, the sizes, the swing and the colours.
 *  The body of every idol differs, so the outfit it wears and each part are measured and fitted to her anew, as the editor does. */
function clone(mod) {
  const note = mod.note, {kind, asset} = note, chosen = new Set(), family = asset.replace(/^[^-]+/, ""), rows = kind === "body" ? catalog.bodies : catalog.hairs, others = rows.filter(row => row.asset !== asset && row.asset.replace(/^[^-]+/, "") === family);
  const go = h("button", {type: "button", className: "main"}), bar = h("progress", {max: 1, value: 0, hidden: true}), told = h("p", {className: "soft", role: "status"});
  const all = h("button", {type: "button", onclick: () => { const add = others.some(row => !chosen.has(row.asset)); for (const row of others) if (add) chosen.add(row.asset); else chosen.delete(row.asset); update(); }}, t("같은 의상의 아이돌 모두", "同じ衣装のアイドル全員", "Every idol of this outfit"));
  const update = () => { fill(); go.disabled = !chosen.size; go.textContent = t(`${chosen.size}벌 만들기`, `${chosen.size}着を作る`, `Make ${chosen.size}`); };
  const foot = h("section", {className: "card"}, h("p", {}, t(`‘${mod.name}’에 한 편집을 고른 의상에도 그대로 넣습니다. 의상마다 모드가 하나씩 생깁니다.`, `「${mod.name}」の編集を、選んだ衣装にもそのまま入れます。衣装ごとにMODが一つできます。`, `Puts everything done in “${mod.name}” on the outfits you choose. Each becomes a mod of its own.`)),
    h("p", {className: "soft"}, note.baked ? t("3D 파일에서 온 모델이라 메시를 그대로 옮깁니다. 아이돌마다 다른 몸매는 따라가지 않습니다.", "3Dファイルのモデルなので、メッシュをそのまま移します。アイドルごとの体型には合わせません。", "The model comes from a 3D file, so the mesh goes over as it is: it is not fitted to each body.")
      : t("입힌 의상과 붙인 부분은 아이돌마다 몸에 맞춰 다시 맞춥니다.", "着せた衣装と付けた部分は、アイドルごとに体に合わせ直します。", "The outfit it wears and the parts on it are fitted to each body anew.")),
    others.length > 0 && h("div", {className: "row"}, all), bar, told, h("div", {className: "row"}, go));
  const fill = pick({kind, fixed: true, title: t("같은 편집을 넣을 의상", "同じ編集を入れる衣装", "Outfits for the same edits"), only: row => row.asset !== asset, chosen, foot, done: row => { if (go.dataset.busy) return; if (!chosen.delete(row.asset)) chosen.add(row.asset); update(); }}), here = screen; update();
  go.onclick = guard(async () => { const list = [...chosen]; let made = 0, failed; go.dataset.busy = "1"; go.disabled = all.disabled = true; bar.hidden = false;
    const own = note.baked || note.images?.length ? await fileOf(mod, note) : null, images = note.images?.length ? await paintedOf(own, note.images) : {};
    for (const [i, to] of list.entries()) { if (screen !== here) break; told.textContent = `${i + 1}/${list.length} · ${label(kind, to)}`; bar.value = i / list.length;
      try { const recipe = {...JSON.parse(JSON.stringify(note)), asset: to, ...note.beside && {beside: newMark()}, ...note.baked && {rename: true}};
        if (recipe.images) recipe.images = recipe.images.map(name => otherName(name, asset, to));
        const files = await filesOf(recipe, note.baked ? own : undefined), body = recipe.donor && await bodyBetween(kind, to, recipe.donor);
        const bodies = Object.fromEntries(await Promise.all((recipe.grafts ?? []).map(async part => [part.id, await bodyBetween(kind, to, part.asset)])));
        const objects = await work("build", {recipe, files, images: Object.fromEntries(Object.entries(images).map(([name, pixels]) => [otherName(name, asset, to), pixels])), platform: state.platform, body, bodies}, share => { bar.value = (i + share) / list.length; });
        await send("add", pack(`${label(kind, to)} (${mod.name})`.slice(0, 80), objects, {...recipe, rename: undefined})); made++; } catch (error) { console.error(error); failed ??= error; } }
    if (screen === here) home(); if (failed) throw failed; say(t(`모드 ${made}개를 만들었습니다.`, `MODを${made}個作りました。`, `${made} mods were made.`)); });
}
/** A picture of the mod itself, under the name that this idol's outfit gives it. */
const otherName = (name, from, to) => name.startsWith(`t_chr_${from}_`) ? `t_chr_${to}_${name.slice(from.length + 7)}` : name;
/** How the body of the idol who owns ``asset`` differs from the one who owns ``donor``, as far as their common outfits tell. */
const bodyBetween = (kind, asset, donor) => bodyFor({kind, asset, donor}, original, async pairs => work("compare", {donor: await original(`mdl_chr_${donor}_${kind}`), original: await original(`mdl_chr_${asset}_${kind}`), pairs})).catch(error => { console.error(error); return undefined; });
const newMark = () => [...crypto.getRandomValues(new Uint8Array(4))].map(v => v.toString(16).padStart(2, "0")).join("");
/** The originals that a recipe needs. An outfit without a picture stays without one. */
async function filesOf(recipe, base) { const files = {}; for (const [key, name] of Object.entries(neededFiles(recipe))) files[key] = base && key === "original" ? base.slice() : await original(name).then(raw => raw.slice()).catch(error => { if (/thumb|figure/i.test(key)) return undefined; throw error; }); return files; }

// ---- The editor ----
/** The file of a mod as it was saved. */
const fileOf = async (mod, note) => new Uint8Array(await (await ask(`item/${mod.id}/${fileName(note, neededFiles(note).original)}`)).arrayBuffer());
/** The pictures that were painted in it, by the name each has in the file. */
async function paintedOf(raw, names) { const images = {}, model = new Model(new Bundle(raw)); for (const texture of model.textures.values()) if (names.includes(texture.name)) images[texture.name] = await pixelsOf(texture); return images; }
async function reopen(mod) {
  const recipe = JSON.parse(JSON.stringify(mod.note)); let images = {}; if (recipe.baked) return edit({recipe, mod, base: await fileOf(mod, recipe)});
  if (recipe.images?.length) { images = await paintedOf(await fileOf(mod, recipe), recipe.images); recipe.images = undefined; }
  await edit({recipe, images, mod});
}
const pixelsOf = ({raw, levels, width, height, block}) => work("decode", {raw: levels[0].raw.slice(), width, height, block});
const PARTS_MOST = 4; // Each brings pictures of its own.
const FADE = .3, REST = 1; // Seconds from one motion to the next, and between two rounds of the same one.

let shortcuts; addEventListener("keydown", event => shortcuts?.(event));
async function edit({recipe, images = {}, mod, base}) {
  const item = itemOf(recipe.kind, recipe.asset); if (!item) throw new Error("mod_original_unknown"); const person = personOf(item.character), file = (asset, kind = recipe.kind) => `mdl_chr_${asset}_${kind}`;
  Object.assign(recipe, {v: 1, colors: recipe.colors ?? [], measure: recipe.measure ?? {}, sway: swaysOf(recipe), cut: recipe.cut ?? {}, grafts: recipe.grafts ?? [], bone: recipe.bone ?? {}}); delete recipe.length; delete recipe.swing;
  const canvas = h("canvas", {ariaLabel: t("의상 3D 보기", "衣装の3D表示", "3D view of the outfit"), role: "img"}), hint = h("span", {className: "hint"}, t("불러오는 중…", "読み込み中…", "Loading…")), tabs = h("div", {className: "chips", role: "tablist"}), panel = h("div", {role: "tabpanel"}), save = h("button", {type: "button", className: "main", disabled: true}, t("저장", "保存", "Save"));
  const MOTIONS = {idle: t("대기", "待機", "Standing"), "action-001": t("동작 1", "動作 1", "Motion 1"), "action-002": t("동작 2", "動作 2", "Motion 2"), "change-001": t("갈아입기", "着替え", "Changing"), "changefinish-001": t("갈아입은 뒤", "着替え後", "After changing"), still: t("팔 벌린 자세", "腕を広げた姿勢", "Arms out")};
  const play = h("button", {type: "button"}), moves = h("select", {ariaLabel: t("동작", "動作", "Motion")}, ...Object.entries(MOTIONS).map(([key, name]) => h("option", {value: key}, name)));
  let dirty = false, sure = false; const leave = h("button", {type: "button"}, t("← 뒤로", "← 戻る", "← Back")); leave.onclick = () => { if (dirty && !sure) { sure = true; leave.textContent = t("저장 안 하고 나가기", "保存せずに戻る", "Leave without saving"); setTimeout(() => { sure = false; leave.textContent = t("← 뒤로", "← 戻る", "← Back"); }, 4000); } else home(); };
  const doCut = h("button", {type: "button", hidden: true}); const ring = h("div", {className: "ring", hidden: true}), frameBox = h("div", {className: "box", hidden: true});
  const undo = h("button", {type: "button", className: "step", ariaLabel: t("되돌리기", "元に戻す", "Undo"), title: t("되돌리기", "元に戻す", "Undo"), disabled: true}, "↶"), redo = h("button", {type: "button", className: "step", ariaLabel: t("다시 하기", "やり直す", "Redo"), title: t("다시 하기", "やり直す", "Redo"), disabled: true}, "↷");
  const here = show(h("header", {className: "row"}, leave, h("h1", {className: "grow"}, label(recipe.kind, recipe.asset)), save), h("div", {className: "edit"}, h("div", {className: "stage"}, canvas, ring, frameBox, h("div", {className: "row history"}, undo, redo), h("div", {className: "row over"}, hint, h("span", {className: "row"}, play, moves), doCut)), h("div", {}, tabs, panel)));
  canvas.addEventListener("pointerdown", () => { hint.hidden = true; }, {once: true}); const view = new View(canvas); view.onplain = () => say(t("이 기기에서 게임의 셰이더가 돌지 않아 간단한 음영으로 보여 줍니다.", "この端末ではゲームのシェーダーが動かないため、簡易表示にしました。", "The game's shaders do not run on this device, so a simple shading is shown."));
  const looks = Promise.all(LOOK_FILES.map(original)).then(files => { if (here === screen) view.setLook(new Look(view.gl, files)); }).catch(error => { console.error(error); view.onplain(error); }); let model, wearer, difference, body, head, face, loading = 0;

  const bodyModel = () => recipe.kind === "body" ? model : body, clips = {}; let actor, playing = !matchMedia("(prefers-reduced-motion: reduce)").matches, act = "idle", clock = 0, spare = 0, now = null, fade = null, wait = 0;
  /** The colours as they are now: on the pictures, and on the outline, which has its own. */
  // While a part is chosen on another outfit, that one stands on the stage: ``source``.
  let source = null; const subject = () => source?.model ?? model;
  const tinted = () => { if (source) return view.setRules([]); view.setRules(recipe.colors); const change = {rules: recipe.colors.map(colorRule), images}; view.setLines(recipe.kind, model.meshes.map(mesh => outlines(mesh, change))); };
  /** All files of the character on one skeleton; the head hangs on the bone of the body. */
  function dress(first) {
    const rows = source ? recipe.kind === "body" ? [["body", source.model, false]] : [["body", body, false], ["hair", source.model, false], ["face", face, false]].filter(([, part]) => part) : [["body", bodyModel(), recipe.kind === "body"], ["hair", recipe.kind === "hair" ? model : head, recipe.kind === "hair"], ["face", face, false]].filter(([, part]) => part);
    if (first) for (const name of ["body", "hair", "face"]) if (!rows.some(([own]) => own === name)) view.setLayer(name, [], false); for (const [name, part, tint] of rows) if (first) view.setLayer(name, part.meshes, tint); else if (name !== "face") view.moveLayer(name, part.meshes); if (first) { if (!source) view.forget(); if (face) face.shown = null; actor = new Actor(rows.map(([name, part]) => [name, part])); } else actor.renew(); move(0, first ? 1 : 12);
  }
  // ---- Taking triangles away. ``chosen`` and ``away`` hold one byte for each triangle of each mesh. ----
  const knife = {mode: "piece", add: true, both: false, through: false, size: 24, ghost: false, only: false, wire: false, turning: false, chosen: [], away: [], turn: 0, screen: null};
  const corners = mesh => { const lists = mesh.whole ?? mesh.parts, all = new Uint32Array(lists.reduce((sum, list) => sum + list.length, 0)); let at = 0; for (const list of lists) { all.set(list, at); at += list.length; } return all; };
  /** Brings the outfit without its cut triangles to the picture. */
  const cut = () => { const {meshes} = subject(); knife.away = meshes.map((mesh, i) => source ? new Uint8Array(sizeOf(mesh)) : goneIn(recipe, model, i)); if (!source) meshes.forEach((mesh, i) => { if (mesh.whole || knife.away[i].some(Boolean)) apply(mesh, knife.away[i]); }); if (knife.chosen.length !== meshes.length || knife.chosen.some((set, i) => set.length !== knife.away[i].length)) knife.chosen = knife.away.map(set => new Uint8Array(set.length)); marked(); };
  const listOf = set => { const out = []; set.forEach((on, t) => { if (on) out.push(t); }); return out; }, countOf = sets => sets.reduce((sum, set) => sum + set.reduce((all, on) => all + on, 0), 0);
  /** What is chosen, in colour; what was cut, as a ghost; the net of all triangles. */
  function marked() {
    const {meshes} = subject(); knife.turn++; const here = cutting(); knife.chosen.forEach((set, i) => set.forEach((on, t) => { if (on && !knife.away[i][t] !== !knife.ghost) set[t] = 0; }));
    view.setTriangles(recipe.kind, meshes.map((mesh, i) => { if (!here || !knife.only || !countOf(knife.chosen)) return mesh.parts; let t = 0; return mesh.parts.map(part => { const out = part.slice(); for (let k = 0; k < part.length; k += 3, t++) if (!knife.chosen[i][t]) out[k + 1] = out[k + 2] = out[k]; return out; }); }));
    view.setMarks(here ? meshes.flatMap((mesh, i) => [knife.wire && {layer: recipe.kind, mesh: i, list: listOf(knife.away[i].map(on => on ? 0 : 1)), ink: [.1, .25, .9, .45], wire: true}, knife.ghost && {layer: recipe.kind, mesh: i, list: listOf(knife.away[i].map((on, t) => on && !knife.chosen[i][t] ? 1 : 0)), ink: [.85, .05, .2, .35]}, {layer: recipe.kind, mesh: i, list: listOf(knife.chosen[i]), ink: knife.ghost ? [.1, .7, .3, .7] : [1, .45, 0, .62], through: true}].filter(Boolean)) : null, i => corners(meshes[i])); offer();
  }
  /** The button on the picture: what happens with the choice. */
  function offer() { const many = countOf(knife.chosen); doCut.hidden = !cutting() || !many; doCut.className = knife.ghost || source ? "main" : "main danger"; doCut.textContent = (source ? t("이 부분 붙이기", "この部分を付ける", "Add this part") : knife.ghost ? t("되살리기", "元に戻す", "Bring back") : t("삭제", "削除", "Delete")) + " " + many.toLocaleString(); }
  doCut.onclick = guard(() => source ? attach() : knife.ghost ? bringBack(false) : removeChosen());
  /** The present picture as numbers; made anew when the model or the view moved. */
  function seen() {
    const key = [view.yaw, view.pitch, view.size, ...view.target, canvas.clientWidth, canvas.clientHeight, knife.turn, knife.ghost].join(); if (knife.screen?.key === key) return knife.screen; const all = view.standing({[recipe.kind]: i => { const list = corners(subject().meshes[i]); for (let t = 0; t < list.length / 3; t++) if (!knife.away[i][t] === knife.ghost) list[t * 3 + 1] = list[t * 3 + 2] = list[t * 3]; return list; }}); if (knife.ghost) all.rows = all.rows.filter(row => row.layer === recipe.kind);
    return knife.screen = Object.assign(screenOf(all.rows, all.matrix, all.width, all.height), {key});
  }
  const spot = (x, y) => { const box = canvas.getBoundingClientRect(); return [x - box.left, y - box.top]; };
  /** Adds triangles of one mesh to the choice, or takes them out of it. */
  function choose3(i, list, add = knife.add) { const mesh = subject().meshes[i], set = knife.chosen[i]; for (const t of knife.both ? [...list, ...mirrored(mesh, list)] : list) if (!knife.away[i][t] !== knife.ghost) set[t] = add ? 1 : 0; }
  const circle = (x, y) => { ring.hidden = knife.mode !== "brush" || !cutting(); Object.assign(ring.style, {left: x - knife.size + "px", top: y - knife.size + "px", width: knife.size * 2 + "px", height: knife.size * 2 + "px"}); };
  let stroke = null;
  const tool = {
    start(clientX, clientY) { const [x, y] = spot(clientX, clientY); if (!["brush", "box"].includes(knife.mode) || knife.turning) return false; const screen = seen(); if (knife.mode === "brush" && !under(screen, x, y, knife.size)) return false; // Beside the model a finger turns it.
      stroke = {screen, x, y, before: knife.chosen.map(set => set.slice())}; if (knife.mode === "brush") this.paint(x, y); return true; },
    paint(x, y) { const {screen} = stroke, far = Math.hypot(x - stroke.x, y - stroke.y), steps = Math.max(1, Math.ceil(far / (knife.size / 2))); for (let k = 1; k <= steps; k++) { const cx = stroke.x + (x - stroke.x) * k / steps, cy = stroke.y + (y - stroke.y) * k / steps, r = knife.size; screen.rows.forEach((row, n) => { if (row.layer === recipe.kind) choose3(row.mesh, area(screen, n, [cx - r, cy - r, cx + r, cy + r], (u, v) => Math.hypot(u - cx, v - cy) <= r, knife.through)); }); } stroke.x = x; stroke.y = y; circle(x, y); const {turn} = knife; marked(); knife.turn = turn; },
    move(clientX, clientY) { const [x, y] = spot(clientX, clientY); if (knife.mode === "brush") return this.paint(x, y); frameBox.hidden = false; Object.assign(frameBox.style, {left: Math.min(x, stroke.x) + "px", top: Math.min(y, stroke.y) + "px", width: Math.abs(x - stroke.x) + "px", height: Math.abs(y - stroke.y) + "px"}); },
    end(clientX, clientY) { if (knife.mode === "box") { const [x, y] = spot(clientX, clientY), rect = [Math.min(x, stroke.x), Math.min(y, stroke.y), Math.max(x, stroke.x), Math.max(y, stroke.y)]; frameBox.hidden = true; if (rect[2] - rect[0] > 3 && rect[3] - rect[1] > 3) stroke.screen.rows.forEach((row, n) => { if (row.layer === recipe.kind) choose3(row.mesh, area(stroke.screen, n, rect, (u, v) => u >= rect[0] && u <= rect[2] && v >= rect[1] && v <= rect[3], knife.through)); }); } stroke = null; marked(); draw(); },
    cancel() { frameBox.hidden = true; if (stroke) knife.chosen = stroke.before; stroke = null; marked(); draw(); },
    hover(clientX, clientY) { circle(...spot(clientX, clientY)); },
  };
  /** A tap chooses a whole piece; on a chosen one it takes the choice back. */
  function touch(x, y) {
    if (!["piece", "island"].includes(knife.mode)) return; const screen = seen(), found = under(screen, ...spot(x, y), 10); if (!found) return; const row = screen.rows[found.row]; if (row.layer !== recipe.kind) return say(recipe.kind === "body" ? t("이 모드에서는 의상만 고칩니다.", "このMODでは衣装だけを編集します。", "This mod changes the outfit only.") : t("이 모드에서는 머리만 고칩니다.", "このMODでは髪だけを編集します。", "This mod changes the hair only."));
    const mesh = subject().meshes[row.mesh], open = n => !knife.away[row.mesh][n] !== knife.ghost, list = (knife.mode === "piece" ? pieceAt(subject(), mesh, found.t) : island(mesh, found.t, open)).filter(open); choose3(row.mesh, list, knife.add && !knife.chosen[row.mesh][found.t]); marked(); draw();
  }
  /** Brings the pictures without painted shade to the model, see even.js: after every change of what is gone, chosen for it, or drawn. */
  let evening = 0, evened = new Set(); const light3 = async quick => {
    const turn = ++evening; if (!quick) await new Promise(done => setTimeout(done, 60)); if (turn !== evening || here !== screen || source || !model) return; const wish = askOf(model, recipe), byName = name => [...model.textures.values()].find(row => row.name === name), now = model; let found = [];
    if (wish) { const slow = setTimeout(() => { if (turn === evening && here === screen) say(t("칠해진 그림자를 펴는 중…", "描かれた影を明るくしています…", "Taking the painted shade away…")); }, 1500); try { const slim = texture => texture && {name: texture.name, width: texture.width, height: texture.height, block: texture.block, levels: [{raw: texture.levels[0].raw.slice()}]}, used = new Set(wish.nets.flatMap(net => net.parts.map(part => part.picture))); found = await work("even", {wish: {...wish, pictures: wish.pictures.map((row, i) => used.has(i) ? {base: slim(row.base), shade: slim(row.shade), form: slim(row.form)} : {})}, images}); } finally { clearTimeout(slow); } }
    if (turn !== evening || here !== screen || now !== model) return; const next = new Set(found.map(row => row.name)); for (const name of evened) if (!next.has(name)) { const texture = byName(name); if (texture) view.setTexture(texture, images[name] ?? await pixelsOf(texture), texture.width, texture.height); }
    for (const {name, pixels} of found) { const texture = byName(name); if (texture) view.setTexture(texture, pixels, texture.width, texture.height); } evened = next; tinted(); };
  /** Writes the cut triangles into the recipe. */
  const keepCut = sets => { recipe.cut = Object.fromEntries(sets.flatMap((set, i) => set.some(Boolean) ? [[i, toText(set)]] : [])); delete recipe.hidden; };
  function removeChosen() {
    const sets = knife.away.map((set, i) => set.map((on, n) => on || knife.chosen[i][n] ? 1 : 0)), count = countOf(sets) - countOf(knife.away); if (count) recipe.even ??= {under: true, by: 1}; keepCut(sets); cut(); knife.chosen.forEach(set => set.fill(0)); marked(); changed(); draw(); evenNow();
    say(t(`면 ${count.toLocaleString()}개를 지웠습니다.`, `面を${count.toLocaleString()}個削除しました。`, `${count.toLocaleString()} triangles deleted.`));
  }
  function bringBack(all) { keepCut(knife.away.map((set, i) => all ? new Uint8Array(set.length) : set.map((on, n) => on && !knife.chosen[i][n] ? 1 : 0))); cut(); knife.chosen.forEach(set => set.fill(0)); if (!countOf(knife.away)) knife.ghost = false; marked(); changed(); draw(); evenNow(); }
  const evenNow = guard(() => recipe.even || evened.size ? light3() : undefined), evenSet = change => { recipe.even = {under: false, by: 1, ...recipe.even, ...change}; changed(); evenNow(); };
  /** Takes the painted shade away on the chosen triangles, or leaves it there again. */
  const evenChosen = on => { const more = {...recipe.even?.more}; knife.chosen.forEach((set, i) => { const old = fromText(more[i] ?? "", set.length); set.forEach((picked, n) => { if (picked) old[n] = on ? 1 : 0; }); if (old.some(Boolean)) more[i] = toText(old); else delete more[i]; }); evenSet({more}); knife.chosen.forEach(set => set.fill(0)); marked(); draw(); };
  let held3 = null; // The motion that goes on after the work.
  function enterCut(shown = true) { held3 = {act, playing, value: moves.value}; playing = false; moves.value = "still"; start("still"); fade = null; if (shown) move(0, 90); run(); view.tool = tool; if (shown) marked(); }
  function leaveCut(shown = true) { view.tool = null; ring.hidden = frameBox.hidden = true; knife.chosen.forEach(set => set.fill(0)); knife.only = knife.ghost = false; marked(); if (held3 && shown) back3(); }
  function back3() { moves.value = held3.value; start(held3.act); playing = held3.playing; run(); move(0, 12); view.draw(); held3 = null; }
  const cutting = () => tab === "cut" || !!source;
  function turnTo(key) { if (key === tab) return; if (source) closeSource(); const from = tab; tab = key; if (from === "cut") leaveCut(); if (key === "cut") enterCut(); }

  // ---- A part of another outfit. ----
  const bodies = new Map(), ready = new Map(); // The difference to the body of another idol, and parts that are ready to be moved about.
  const bodyOf = asset => { if (!bodies.has(asset)) { const found = bodyFor({kind: recipe.kind, asset: recipe.asset, donor: asset}, original, async pairs => work("compare", {donor: await original(file(asset)), original: await original(file(recipe.asset)), pairs})); found.catch(() => bodies.delete(asset)); bodies.set(asset, found); } return bodies.get(asset); };
  const bodiesOf = async grafts => Object.fromEntries(await Promise.all(grafts.map(async ({id, asset}) => [id, await bodyOf(asset)])));
  /** The outfit with these parts on it, before all other edits. */
  async function assembled(grafts) { const want = {...recipe, grafts}, files = {}; for (const [key, name] of Object.entries(neededFiles(want))) if (!/thumb/i.test(key)) files[key] = (recipe.baked && key === "original" ? base : await original(name)).slice(); return new Model(new Bundle(await work("assemble", {recipe: want, files, body: difference, bodies: await bodiesOf(grafts)}))); }
  async function openSource(asset) {
    const word = hint.textContent, other = new Model(new Bundle((await original(file(asset))).slice())); if (here !== screen || tab !== "part") return; other.reset(); source = {asset, model: other}; knife.chosen = []; knife.ghost = knife.only = false; view.setMarks(null); enterCut(false); dress(true); cut(); tinted(); view.draw(); draw(); hint.hidden = false; hint.textContent = t("불러오는 중…", "読み込み中…", "Loading…"); try { await textured(other, false); } finally { if (here === screen) hint.textContent = word; }
  }
  function closeSource() { leaveCut(false); source = null; knife.chosen = []; dress(true); cut(); tinted(); view.draw(); if (held3) back3(); }
  async function attach() {
    if (!countOf(knife.chosen)) throw new Error("graft_empty"); const {asset} = source, part = {id: nextNumber(model, recipe.grafts), asset, faces: toText(Uint8Array.from(knife.chosen.flatMap(set => [...set]))), place: {}}; closeSource(); draw();
    await busy(async () => { const before = recipe.grafts; recipe.grafts = [...before, part]; try { await load(); changed(); } catch (error) { recipe.grafts = before; await load().catch(() => {}); throw error; } finally { draw(); } say(t("붙였습니다. 아래에서 자리와 크기를 맞출 수 있습니다.", "付けました。下で位置と大きさを調整できます。", "Added. Its place and size can be set below.")); }, true)();
  }
  const takeOff = part => busy(async () => { const before = {grafts: recipe.grafts, cut: recipe.cut, even: recipe.even}, sets = Object.entries(recipe.cut).map(([i, text]) => [i, withoutParts(text, model.meshes[i], n => numberOf(model.meshes[i].materials[n]) === part.id)]); recipe.grafts = recipe.grafts.filter(row => row !== part); recipe.cut = Object.fromEntries(sets.filter(([, text]) => text)); if (recipe.even?.more) recipe.even = {...recipe.even, more: Object.fromEntries(Object.entries(recipe.even.more).map(([i, text]) => [i, withoutParts(text, model.meshes[i], n => numberOf(model.meshes[i].materials[n]) === part.id)]).filter(([, text]) => text))}; recipe.sway = Object.fromEntries(Object.entries(recipe.sway).filter(([key]) => !key.endsWith("_g" + part.id)));
    try { await load(); changed(); } catch (error) { Object.assign(recipe, before); await load().catch(() => {}); throw error; } finally { draw(); } }, true);
  /** Moves a part about without making the file anew; ``last``: the slider was let go. */
  async function put(part, last) {
    if (!ready.has(part.id)) { const mark = loading, found = Promise.all([assembled([]), original(file(part.asset)), bodyOf(part.asset)]).then(([to, raw, difference]) => prepare(to, new Model(new Bundle(raw.slice())), {faces: part.faces, body: difference})); ready.set(part.id, found); found.catch(() => { if (mark === loading) ready.delete(part.id); }); }
    const prepared = await ready.get(part.id); if (here !== screen || source || !recipe.grafts.includes(part) || !model) return; preview(model, part.id, prepared, part.place); if (last) { shape(model, recipe, wearer, difference); dress(true); cut(); tinted(); view.draw(); } else reshape();
  }
  const clip = async name => new Motion(new Bundle(await original(name)));
  const start = key => { act = key; clock = 0; wait = 0; fade = now && {from: now, left: FADE}; };
  /** The next picture: ``by`` seconds later, with ``steps`` more sixtieths of a second for the cloth. */
  function move(by, steps = 0) {
    knife.turn++; clock += by; spare += by * 60; const more = Math.min(6, Math.floor(spare)); spare -= Math.floor(spare); const rest = clips.idle, own = clips[act]; let shapes = new Map();
    if (act === "still" || !rest) { actor.still(); now = null; } else { let m;
      if (own && own !== rest && clock <= own.length) { m = own.muscles(clock); shapes = own.shapes(clock); } else { m = rest.muscles(0); shapes = rest.shapes(0); m[45] += .05 * Math.sin(clock * 1.7); if (own && own !== rest) { if (!wait) { wait = clock; fade = {from: now, left: FADE}; } else if (clock > wait + REST && playing) start(act); } } // Quiet breath between the motions.
      if (fade?.from) { const share = fade.left / FADE, from = fade.from; for (const at of [10, 17, 24]) { let same = 0; for (let i = at; i < at + 4; i++) same += m[i] * from[i]; if (same < 0) for (let i = at; i < at + 4; i++) m[i] = -m[i]; } m = m.map((value, i) => value + (from[i] - value) * share * share * (3 - 2 * share)); fade.left -= by; if (fade.left <= 0) fade = null; }
      now = m; actor.pose(m); }
    actor.finish(steps + more); const top = actor.facing("Head"); if (top) view.setHead(...top);
    if (face) { const key = JSON.stringify([...shapes]); if (key !== face.shown) { face.shown = key; view.moveLayer("face", face.meshes.map(mesh => ({positions: face.mold(mesh, shapes)}))); } } for (const [name, {model: part}] of actor.parts) view.poseLayer(name, part.meshes.map(mesh => actor.matrices(name, mesh)));
  }
  const run = () => { play.textContent = playing ? "❚❚" : "▶\uFE0E"; play.ariaLabel = playing ? t("멈추기", "止める", "Pause") : t("움직이기", "動かす", "Play"); view.play(playing && actor ? by => move(by) : null); view.draw(); };
  play.onclick = () => { playing = !playing; run(); }; moves.onchange = guard(async () => { const key = moves.value; if (!MOTIONS[key]) return; if (!(key in clips) && key !== "still") clips[key] = await clip(`mot_dress_chr_cmn_${key}-${person.motion}_in`); if (here !== screen || moves.value !== key) return; start(key); if (!playing) { playing = true; run(); } });
  const beside = new Map(); // The other files of the character stay as they are while the outfit changes.
  const reshape = () => { if (!model) return; shape(model, recipe, wearer, difference); resize(model, recipe.bone); dress(false); };
  const textured = async (part, own) => { const jobs = [...new Set(part.materials.flatMap(material => Object.values(material.slots)))].filter(texture => texture?.block && (own || !view.textures.has(texture))); await Promise.all(jobs.map(async texture => { const pixels = own && images[texture.name] ? images[texture.name] : await pixelsOf(texture); if (here === screen) view.setTexture(texture, pixels, texture.width, texture.height); })); };
  async function load() {
    const turn = ++loading; save.disabled = true; hint.textContent = t("불러오는 중…", "読み込み中…", "Loading…"); const open = async name => new Model(new Bundle((await original(name)).slice())), maybe = name => { if (!beside.has(name)) beside.set(name, open(name).catch(() => { beside.delete(name); return null; })); return beside.get(name); };
    ready.clear(); const parts = recipe.grafts.length > 0, compared = () => bodyFor(recipe, original, async pairs => work("compare", {donor: await original(file(recipe.donor)), original: await original(file(recipe.asset)), pairs})); if (parts) { difference = await compared(); if (here !== screen || turn !== loading) return false; }
    const [main, own, paint, other, skin, feel] = await Promise.all([parts ? assembled(recipe.grafts) : recipe.baked ? new Model(new Bundle(base.slice())) : open(file(recipe.donor ?? recipe.asset)), recipe.donor && !parts ? open(file(recipe.asset)) : null, recipe.paint && !parts ? open(file(recipe.paint)) : null,
      recipe.kind === "body" ? maybe(file(item.hair ?? person.id + "-base-00", "hair")) : maybe(file((catalog.bodies.find(row => row.character === person.id && row.hair === item.asset) ?? catalog.bodies.find(row => row.character === person.id)).asset, "body")), maybe(file(person.face, "face")), recipe.feel ? open(file(recipe.feel)) : null]);
    if (here !== screen || turn !== loading) return false; if (paint && !sameCut(main, paint)) throw new Error("editor_cut_differs");
    model = main; model.feel = feel ?? undefined; wearer = own; face = skin; if (recipe.kind === "body") head = other; else body = other; if (!bodyModel()) throw new Error("mod_original_missing"); body?.reset(); head?.reset(); face?.reset();
    if (paint) takePictures(model, paint);
    if (!parts) difference = await compared(); if (here !== screen || turn !== loading) return false;
    clips.idle ??= person.rest ? await clip(`mot_all_chr_${person.id}_idle-001_pose`).catch(() => null) : null; if (here !== screen || turn !== loading) return false; view.play(null); shape(model, recipe, wearer, difference); dress(true); cut(); if (recipe.hidden) keepCut(knife.away); run(); tinted(); await looks; await textured(model, true); evened = new Set(); await light3(true); if (here !== screen || turn !== loading) return false; save.disabled = false; await Promise.all([head, body, face].map(part => part && textured(part, false))); if (turn === loading) hint.textContent = t("끌어서 돌리고 두 손가락으로 확대", "ドラッグで回転、2本指で拡大", "Drag to turn, pinch to zoom"); return true;
  }
  // Every state that the outfit was in: the recipe, the changed pictures and the model from a 3D file.
  const STEPS = 60, PICTURES = 12, past = []; let step = -1, pause;
  const present = () => ({recipe: JSON.stringify(recipe), images: {...images}, base}), alike = (a, b) => a.recipe === b.recipe && a.base === b.base && Object.keys({...a.images, ...b.images}).every(name => a.images[name] === b.images[name]);
  const steps = () => { undo.disabled = step <= 0 || save.disabled; redo.disabled = step >= past.length - 1 || save.disabled; dirty = !past.length || !alike(past[step], saved); }; let saved;
  /** Remembers the present state, unless it is the last one. The oldest go when there are too many or their pictures need much room. */
  function remember() { clearTimeout(pause); pause = null; const now = present(); if (step >= 0 && alike(past[step], now)) return steps(); past.splice(step + 1); past.push(now); while (past.length > STEPS || past.length > 2 && new Set(past.flatMap(row => [...Object.values(row.images), ...row.base ? [row.base] : []])).size > PICTURES) past.shift(); step = past.length - 1; saved ??= now; steps(); }
  /** A change was made; a slider that still moves becomes one step. */
  let held = false; const changed = () => { dirty = true; if (held) return; undo.disabled = false; clearTimeout(pause); pause = setTimeout(remember, 400); };
  const travel = by => guard(async () => { if (save.disabled || !model) return; if (source) { closeSource(); return draw(); } if (pause) remember(); const to = past[step + by]; if (!to) return; const from = past[step], old = JSON.parse(from.recipe), next = JSON.parse(to.recipe); step += by; for (const key of Object.keys(recipe)) delete recipe[key]; Object.assign(recipe, next); images = {...to.images}; base = to.base;
    if (from.base !== to.base || ["donor", "paint", "baked", "feel"].some(key => old[key] !== next[key]) || JSON.stringify(old.grafts) !== JSON.stringify(next.grafts)) await load(); else { reshape(); cut(); for (const name of new Set([...Object.keys(from.images), ...Object.keys(to.images)])) if (from.images[name] !== to.images[name]) { const texture = [...model.textures.values()].find(row => row.name === name); if (texture) view.setTexture(texture, images[name] ?? await pixelsOf(texture), texture.width, texture.height); } tinted(); evenNow(); } steps(); draw(); });
  undo.onclick = travel(-1); redo.onclick = travel(1);
  shortcuts = event => { if (!document.contains(canvas) || !(event.ctrlKey || event.metaKey) || event.target?.type === "text") return; const key = event.key.toLowerCase(); if (key === "z" || key === "y") { event.preventDefault(); (key === "y" || event.shiftKey ? redo : undo).click(); } };
  /** Tries another outfit or another idol's colours, and returns to the former choice when it does not fit. */
  const swap = async change => { const before = {...recipe}; Object.assign(recipe, change); if ("donor" in change || "baked" in change) { recipe.cut = {}; delete recipe.hidden; delete recipe.even; } try { await load(); changed(); } catch (error) { for (const key of Object.keys(change)) recipe[key] = before[key]; recipe.cut = before.cut; recipe.even = before.even; await load().catch(() => {}); throw error; } finally { draw(); } };

  const slide = (text, value, [min, max, step], format, input, quiet, done) => { const output = h("output", {}, format(value)); return h("label", {className: "slide"}, h("span", {}, text), h("input", {type: "range", min, max, step, value, oninput: event => { const now = Number(event.target.value); output.textContent = format(now); if (!quiet) changed(); input(now); }, onchange: () => done?.()}), output); };
  const percent = value => (value > 0 ? "+" : "") + Math.round(value * 100) + "%", hex = color => "#" + color.map(v => v.toString(16).padStart(2, "0")).join(""), fromHex = text => [1, 3, 5].map(i => parseInt(text.slice(i, i + 2), 16));
  const NAMES = {chest: t("가슴둘레", "胸囲", "Chest"), waist: t("허리둘레", "ウエスト", "Waist"), hip: t("엉덩이둘레", "ヒップ", "Hips"), shoulder: t("어깨너비", "肩幅", "Shoulders"), upperArm: t("위팔 굵기", "上腕", "Upper arms"), lowerArm: t("아래팔 굵기", "前腕", "Forearms"), thigh: t("허벅지 굵기", "太もも", "Thighs"), calf: t("종아리 굵기", "ふくらはぎ", "Calves"), torso: t("상체 길이", "胴の長さ", "Torso length"), arm: t("팔 길이", "腕の長さ", "Arm length"), leg: t("다리 길이", "脚の長さ", "Leg length")};
  const PARTS = {skirt: t("치마", "スカート", "Skirt"), ribbon: t("리본", "リボン", "Ribbon"), hair: t("머리카락", "髪", "Hair"), sleeve: t("소매", "袖", "Sleeves"), coat: t("겉옷", "上着", "Coat"), shirt: t("상의 자락·프릴", "裾・フリル", "Hem and frills"), tie: t("넥타이·스카프", "ネクタイ", "Tie"), necklace: t("목걸이", "ネックレス", "Necklace"), strap: t("끈·줄·벨트", "ひも・ベルト", "Straps and belts"), sock: t("양말·각반", "靴下", "Socks"), charm: t("장식", "飾り", "Charms"), wing: t("날개", "羽", "Wings"), tail: t("꼬리", "しっぽ", "Tail"), ear: t("귀·귀걸이", "耳・イヤリング", "Ears"), other: t("그 밖", "その他", "Other")};
  const WORDS = [[/_g\d+$/, t("붙인", "移植した", "Added")], [/^Left/, t("왼쪽", "左", "Left")], [/^Right/, t("오른쪽", "右", "Right")], [/^(Center|Middle)/, t("가운데", "中央", "Middle")], [/Neck/, t("목", "首", "Neck")], [/Shoulder/, t("어깨", "肩", "Shoulder")], [/UpLeg/, t("허벅지", "太もも", "Thigh")], [/(?<!Up)Leg/, t("다리", "脚", "Leg")], [/Arm|Furisode/, t("팔", "腕", "Arm")], [/Hand/, t("손", "手", "Hand")], [/Foot|Shoe/, t("발", "足", "Foot")], [/Ear/, t("귀", "耳", "Ear")], [/Front/, t("앞", "前", "Front")], [/Back/, t("뒤", "後ろ", "Back")], [/Side(?!d)/, t("옆", "横", "Side")], [/InSide/, t("안쪽", "内側", "Inside")], [/OutSide/, t("바깥쪽", "外側", "Outside")], [/Up(?!Leg|Arm)|Top/, t("위", "上", "Top")], [/Under|Down|Bottom/, t("아래", "下", "Below")]];
  /** Names for the strands of one kind: from the words in the names of their bones, with numbers where two are alike. */
  const strandNames = strands => { const texts = strands.map(({name}) => WORDS.filter(([test]) => test.test(name)).map(([, word]) => word).join(" ") || t("하나", "一つ", "One")), count = new Map(); return texts.map(text => { const same = texts.filter(other => other === text).length, n = (count.get(text) ?? 0) + 1; count.set(text, n); return same > 1 ? `${text} ${n}` : text; }); };
  Object.assign(PARTS, {chest: t("가슴", "胸", "Chest"), hip: t("엉덩이", "お尻", "Hips"), flesh: t("팔·다리 살", "腕・脚の肉", "Arms and legs"), collider: t("몸의 충돌 공", "体の当たり判定", "Body colliders"), link: t("치마 가닥 연결", "スカートのつなぎ", "Skirt links"), furisode: t("후리소데 소매", "振袖", "Furisode sleeves")});
  WORDS.push([/Pelvis|^Hips$/, t("골반", "骨盤", "Pelvis")], [/^Spine\d?$/, t("몸통", "胴", "Trunk")], [/^Head$/, t("머리", "頭", "Head")], [/Bust|Breast/, t("가슴", "胸", "Chest")]);
  const ASKED = {collider: {ball: t("크기", "大きさ", "Size")}, link: {ball: t("가닥 사이 간격", "すき間", "Gap between strands")}, furisode: {soft: t("팔을 따르는 정도", "腕への追従", "Follows the arm"), range: t("움직이는 폭", "動く幅", "Reach")}};
  const SWAYS = {length: t("길이", "長さ", "Length"), thick: t("굵기", "太さ", "Thickness"), flare: t("벌어짐", "広がり", "Flare"), soft: t("흔들림", "揺れやすさ", "Sway"), spring: t("출렁임", "弾み", "Bounce"), mass: t("무게", "重さ", "Weight"), range: t("움직이는 폭", "動く幅", "Reach"), ball: t("몸과의 간격", "体との間隔", "Distance to the body")};
  const hanging = {kind: null, strand: null}; let glow;
  let frame;
  const elsewhere = options => { frame = [...page.children]; const mark = screen; pick({kind: recipe.kind, fixed: true, back: () => back(), ...options, done: row => { back(); return options.done(row); }}); function back() { page.replaceChildren(...frame); screen = mark; view.draw(); } };

  const PLACES = {x: t("좌우", "左右", "Sideways"), y: t("위아래", "上下", "Up and down"), z: t("앞뒤", "前後", "Back and forth"), size: t("크기", "大きさ", "Size"), turn: t("돌리기", "回転", "Turn"), tilt: t("앞뒤 기울기", "前後の傾き", "Tilt"), lean: t("좌우 기울기", "左右の傾き", "Lean")};
  /** The tools that choose triangles, for deleting and for bringing a part of another outfit. */
  function chooser() {
    const count = countOf(knife.chosen), gone = countOf(knife.away), toggle = (key, text) => h("button", {type: "button", ariaPressed: String(!!knife[key]), onclick: () => { knife[key] = !knife[key]; marked(); draw(); }}, text), mode = (key, text) => h("button", {type: "button", ariaPressed: String(knife.mode === key), onclick: () => { knife.mode = key; knife.turning = false; ring.hidden = true; draw(); }}, text), paints = ["brush", "box"].includes(knife.mode);
    return [source && h("p", {}, h("strong", {}, label(recipe.kind, source.asset)), " ", t("에서 가져올 부분을 고르세요.", "から移す部分を選んでください。", ": choose the part to bring.")), h("div", {className: "chips"}, mode("piece", t("조각", "パーツ", "Piece")), mode("island", t("이어진 전체", "つながった全体", "All connected")), mode("brush", t("붓", "ブラシ", "Brush")), mode("box", t("네모", "四角", "Box"))),
        h("p", {className: "soft"}, {piece: t("모델을 누르면 같은 옷감끼리 한 조각으로 골라집니다. 다시 누르면 풀립니다.", "モデルをタップすると同じ布が一つのパーツとして選ばれます。もう一度タップで解除します。", "Tap the model to choose cloth of one kind as a piece. Tap again to let go."), island: t("누른 곳과 이어진 면을 모두 고릅니다.", "タップした場所につながる面をすべて選びます。", "Chooses everything that hangs together with the place you tap."), brush: t("모델 위를 문질러 고릅니다. 모델 바깥을 끌면 돌아가고, 두 손가락으로 확대합니다.", "モデルの上をなぞって選びます。モデルの外をドラッグすると回転、2本指で拡大します。", "Rub over the model to choose. Drag beside it to turn it, pinch to zoom."), box: t("화면에 네모를 그려 고릅니다.", "画面に四角を描いて選びます。", "Draw a box on the picture to choose.")}[knife.mode]),
        h("div", {className: "chips"}, h("button", {type: "button", ariaPressed: String(knife.add), onclick: () => { knife.add = true; draw(); }}, t("＋ 고르기", "＋ 選ぶ", "+ Choose")), h("button", {type: "button", ariaPressed: String(!knife.add), onclick: () => { knife.add = false; draw(); }}, t("－ 빼기", "－ 外す", "− Let go")), paints && toggle("turning", t("화면 돌리기", "画面を回す", "Turn the view")), toggle("both", t("좌우 함께", "左右同時", "Both sides")), paints && toggle("through", t("뒤쪽까지", "裏側まで", "Through"))),
        knife.mode === "brush" && slide(t("붓 크기", "ブラシの大きさ", "Brush size"), knife.size, [4, 80, 1], value => String(value), value => { knife.size = value; circle(canvas.clientWidth / 2, canvas.clientHeight / 2); }, true),
        h("section", {className: "card"}, h("div", {className: "row"}, h("strong", {className: "grow"}, t(`고른 면 ${count.toLocaleString()}개`, `選んだ面 ${count.toLocaleString()}個`, `${count.toLocaleString()} chosen`)), source ? h("button", {type: "button", className: "main", disabled: !count, onclick: guard(attach)}, t("이 부분 붙이기", "この部分を付ける", "Add this part")) : knife.ghost ? h("button", {type: "button", className: "main", disabled: !count, onclick: () => bringBack(false)}, t("되살리기", "元に戻す", "Bring back")) : h("button", {type: "button", className: "main danger", disabled: !count, onclick: guard(removeChosen)}, t("삭제", "削除", "Delete"))),
          h("div", {className: "row"}, h("button", {type: "button", disabled: !count, onclick: () => { knife.chosen.forEach(set => set.fill(0)); marked(); draw(); }}, t("고르기 취소", "選択解除", "Choose nothing")), h("button", {type: "button", disabled: !count, onclick: () => { knife.chosen = knife.chosen.map((set, i) => wider(subject().meshes[i], set, true)); marked(); draw(); }}, t("넓히기", "広げる", "Wider")), h("button", {type: "button", disabled: !count, onclick: () => { knife.chosen = knife.chosen.map((set, i) => wider(subject().meshes[i], set, false)); marked(); draw(); }}, t("좁히기", "狭める", "Narrower"))),
          h("div", {className: "row"}, !knife.ghost && toggle("only", t("고른 것만 보기", "選択だけ表示", "Show only these")), toggle("wire", t("철망 보기", "ワイヤー表示", "Show the net")))),
        source ? h("button", {type: "button", onclick: () => { closeSource(); draw(); }}, t("그만두고 돌아가기", "やめて戻る", "Back without adding")) : h("section", {className: "card"}, h("div", {className: "row"}, h("strong", {className: "grow"}, t(`지운 면 ${gone.toLocaleString()}개`, `削除した面 ${gone.toLocaleString()}個`, `${gone.toLocaleString()} deleted`)), h("button", {type: "button", disabled: !gone, ariaPressed: String(knife.ghost), onclick: () => { knife.ghost = !knife.ghost; knife.only = false; knife.chosen.forEach(set => set.fill(0)); marked(); draw(); }}, t("지운 곳 보기", "削除した所を表示", "Show what is gone")), h("button", {type: "button", disabled: !gone, onclick: () => bringBack(true)}, t("모두 되살리기", "すべて元に戻す", "Bring all back"))),
          knife.ghost && h("p", {className: "soft"}, t("빨간 곳에서 되살릴 부분을 고른 다음 되살리기를 누르세요.", "赤い部分から戻したい所を選び、「元に戻す」を押してください。", "Choose from the red parts, then press Bring back."))),
        !source && h("section", {className: "card"}, h("strong", {}, t("칠해진 그림자", "描かれた影", "Painted shade")), h("p", {className: "soft"}, t("옷 그림에는 위에 놓인 옷의 그림자가 칠해져 있습니다. 옆 천의 색에 맞춰 밝게 폅니다. 주름과 무늬는 남습니다.", "服の絵には、上に重なる服の影が描き込まれています。隣の布の色に合わせて明るくします。しわや模様は残ります。", "The pictures of the clothes hold the shade of what lies over them. This brightens it to the colour of the cloth beside it; folds and prints stay.")),
          h("div", {className: "row"}, h("button", {type: "button", ariaPressed: String(!!recipe.even?.under), onclick: () => { evenSet({under: !recipe.even?.under}); draw(); }}, t("지운 옷 아래 펴기", "削除した服の下を明るく", "Under what is deleted")), !knife.ghost && h("button", {type: "button", disabled: !count, onclick: () => evenChosen(true)}, t("고른 곳 펴기", "選んだ所を明るく", "Where I chose")), Object.keys(recipe.even?.more ?? {}).length > 0 && h("button", {type: "button", onclick: () => { if (count) evenChosen(false); else { evenSet({more: undefined}); draw(); } }}, count ? t("고른 곳 되돌리기", "選んだ所を戻す", "Undo where I chose") : t("고른 곳 모두 되돌리기", "選んだ所をすべて戻す", "Undo all I chose"))),
          (recipe.even?.under || recipe.even?.more) && h("div", {className: "row"}, [["fold", t("주름 남기기", "しわを残す", "Keep folds")], ["clean", t("완전히 지우기", "完全に消す", "Clean colour")], ["flat", t("명암까지 없애기", "陰影もなくす", "No shading at all")]].map(([key, text]) => h("button", {type: "button", ariaPressed: String((recipe.even.how ?? "fold") === key), onclick: () => { evenSet({how: key}); draw(); }}, text))),
          (recipe.even?.under || recipe.even?.more) && h("p", {className: "soft"}, {fold: t("가려져 있던 만큼만 밝게 합니다.", "隠れていた分だけ明るくします。", "Only as much as the part had shaded."), clean: t("옆 천의 밝은 색으로 채웁니다. 솔기와 무늬만 남습니다.", "隣の布の明るい色で塗ります。縫い目と模様だけ残ります。", "Filled with the bright colour of the cloth beside it. Only seams and prints stay."), flat: t("그늘진 면도 밝은 색으로 만들어, 게임이 드리우는 그림자도 거기에는 보이지 않습니다.", "影の面も明るい色にするので、ゲームが落とす影もそこには見えません。", "Its shaded side is bright too, so shadows cast by the game do not show there either.")}[recipe.even.how ?? "fold"]),
          (recipe.even?.under || recipe.even?.more) && slide(t("세기", "強さ", "Strength"), recipe.even.by ?? 1, [0, 1, .05], value => Math.round(value * 100) + "%", value => evenSet({by: value}))),
        !source && h("p", {className: "soft"}, t("옷에 가린 안쪽은 게임 모델에 만들어져 있지 않은 곳이 많아, 지우면 구멍이 보일 수 있습니다.", "服に隠れた内側は作られていない所が多く、削除すると穴が見えることがあります。", "Much of what clothes hide is not modelled, so a hole may show."))].filter(Boolean);
  }
  const TABS = {
    color: [t("색", "色", "Colour"), () => {
      const rows = recipe.colors.map((color, i) => h("section", {className: "card"}, h("div", {className: "row"}, h("span", {className: "swatch", ariaHidden: "true"}), h("span", {}, "→"), h("input", {type: "color", value: hex(color.to), ariaLabel: t("새 색", "新しい色", "New colour"), oninput: event => { color.to = fromHex(event.target.value); changed(); tinted(); }}), h("span", {className: "grow"}), h("button", {type: "button", className: "bad", onclick: () => { recipe.colors.splice(i, 1); changed(); tinted(); draw(); }}, t("지우기", "削除", "Remove"))),
        slide(t("범위", "範囲", "Range"), color.range, [.01, .3, .005], value => Math.round(value * 100), value => { color.range = value; tinted(); }))); rows.forEach((row, i) => { row.querySelector(".swatch").style.background = hex(recipe.colors[i].from); });
      const source = recipe.donor ?? recipe.asset, own = source.replace(/^[^-]+/, "");
      return [h("p", {}, t("모델에서 바꿀 색을 누른 다음 새 색을 고르세요.", "モデルの変えたい色をタップし、新しい色を選んでください。", "Tap a colour on the model, then choose a new one.")), recipe.colors.length >= 8 && h("p", {className: "soft"}, t("색은 8개까지 바꿀 수 있습니다.", "8色まで変更できます。", "Up to 8 colours can be changed.")), ...rows,
        recipe.kind === "body" && !recipe.baked && h("button", {type: "button", onclick: () => elsewhere({title: t("색을 가져올 아이돌", "色を使うアイドル", "Whose colours to use"), only: row => row.asset !== source && row.asset.replace(/^[^-]+/, "") === own, done: guard(row => swap({paint: row.asset}))})}, t("같은 의상의 다른 아이돌 색 쓰기", "同じ衣装の別のアイドルの色を使う", "Use another idol's colours of this outfit")),
        recipe.paint && h("p", {}, label("body", recipe.paint), " ", h("button", {type: "button", onclick: guard(() => swap({paint: undefined}))}, t("원래 색으로", "元の色に戻す", "Original colours")))]; }],
    picture: [t("그림", "画像", "Pictures"), () => [h("p", {}, t("옷의 그림을 PNG로 꺼내 그림 앱에서 고친 뒤 다시 넣을 수 있습니다.", "衣装の画像をPNGで取り出し、お絵かきアプリで編集して戻せます。", "Take the pictures of the outfit out as PNG, change them in a drawing app and put them back.")),
      ...pictures(model).flatMap(({key, base, shade}) => [[base, t("밝은 면", "明るい面", "Lit side")], [shade, t("그늘", "影", "Shade")]].filter(([texture]) => texture).map(([texture, side]) => h("section", {className: "card"}, h("strong", {}, `${key.replace(/^g\d+_t_chr_(.*?-\d\d)_/, (_, asset) => label(recipe.kind, asset) + " ")} · ${side}`), h("p", {className: "soft"}, `${texture.width}×${texture.height}` + (images[texture.name] ? " · " + t("바꿈", "変更済み", "changed") : "")), h("div", {className: "row"},
        h("button", {type: "button", onclick: guard(async () => { const pixels = images[texture.name] ?? await pixelsOf(texture), sheet = h("canvas", {width: texture.width, height: texture.height}); sheet.getContext("2d").putImageData(flip(pixels, texture.width, texture.height), 0, 0); await give(texture.name + ".png", null, await new Promise(done => sheet.toBlob(done, "image/png"))); })}, t("PNG로 꺼내기", "PNGで取り出す", "Export PNG")),
        h("button", {type: "button", onclick: guard(async () => { const file = await choose("image/png,image/*"); if (!file) return; images[texture.name] = (await readPicture(file, texture)).pixels; view.setTexture(texture, images[texture.name], texture.width, texture.height); tinted(); changed(); evenNow(); draw(); })}, t("PNG 넣기", "PNGを入れる", "Import PNG")),
        images[texture.name] && h("button", {type: "button", onclick: guard(async () => { delete images[texture.name]; view.setTexture(texture, await pixelsOf(texture), texture.width, texture.height); tinted(); changed(); evenNow(); draw(); })}, t("원래대로", "元に戻す", "Original"))))))]],
    cloth: [t("길이·흔들림", "長さ・揺れ", "Length and sway"), () => {
      const strands = [...model.strands(), ...model.others()], kinds = Object.keys(PARTS).filter(kind => strands.some(row => row.kind === kind)); if (!kinds.length) return [h("p", {}, t("이 모델에는 흔들리는 부분이 없습니다.", "揺れる部分がありません。", "Nothing on this model swings."))]; if (!kinds.includes(hanging.kind)) Object.assign(hanging, {kind: kinds[0], strand: null});
      const own = strands.filter(row => row.kind === hanging.kind), names = strandNames(own); if (!own.some(row => row.name === hanging.strand)) hanging.strand = null; const name = hanging.strand ? `${hanging.kind}/${hanging.strand}` : hanging.kind, now = recipe.sway[name] ?? {}, changedIn = key => Object.keys(recipe.sway).some(row => row === key || row.startsWith(key + "/"));
      const pick = (text, on, touched, go) => h("button", {type: "button", ariaPressed: String(on), onclick: () => { go(); draw(); show3(); }}, text + (touched ? " •" : "")), set = (key, value) => { const row = {...recipe.sway[name], [key]: value}; if (!value) delete row[key]; const next = {...recipe.sway, [name]: row}; if (!Object.keys(row).length) delete next[name]; recipe.sway = next; reshape(); };
      /** Shows for a moment which cloth the sliders move. */
      const show3 = () => { const bones = new Set((hanging.strand ? own.filter(row => row.name === hanging.strand) : own).flatMap(row => row.rows.map(item => item.bone))); clearTimeout(glow); view.setMarks(model.meshes.map((mesh, i) => { const all = corners(mesh), on = mesh.bones.map(id => bones.has(model.bones.get(id)?.name)), list = []; for (let n = 0; n < all.length / 3; n++) { let sum = 0; for (let k = 0; k < 3; k++) for (let j = all[n * 3 + k] * 4, end = j + 4; j < end; j++) if (on[mesh.joints[j]]) sum += mesh.weights[j]; if (sum > 1.2) list.push(n); } return {layer: recipe.kind, mesh: i, list, ink: [.1, .55, 1, .5], through: true}; }), i => corners(model.meshes[i])); glow = setTimeout(() => { if (here === screen && !cutting()) view.setMarks(null); }, 1500); };
      return [h("div", {className: "chips"}, ...kinds.map(kind => pick(PARTS[kind], kind === hanging.kind, changedIn(kind), () => { Object.assign(hanging, {kind, strand: null}); }))), h("div", {className: "chips"}, pick(t("전체", "全体", "All"), !hanging.strand, !!recipe.sway[hanging.kind], () => { hanging.strand = null; }), ...own.length > 1 ? own.map((row, i) => pick(names[i], row.name === hanging.strand, !!recipe.sway[`${row.kind}/${row.name}`], () => { hanging.strand = row.name; })) : []),
        h("section", {className: "card"}, ...(TUNE[hanging.kind] ? Object.entries(TUNE[hanging.kind]) : Object.keys(SWAYS).filter(key => key !== "thick" || !["skirt", "shirt", "coat"].includes(hanging.kind)).map(key => [key, SWAY[key]])).map(([key, [low, high]]) => slide(ASKED[hanging.kind]?.[key] ?? SWAYS[key], now[key] ?? 0, [low, high, .01], percent, value => set(key, value)))),
        ["chest", "hip", "flesh"].includes(hanging.kind) && h("div", {className: "row"}, h("button", {type: "button", onclick: () => elsewhere({title: t("흔들림을 가져올 의상", "揺れを使う衣装", "Whose swing to use"), only: row => row.asset !== recipe.asset, done: guard(row => swap({feel: row.asset}))})}, t("다른 의상의 흔들림 가져오기", "別の衣装の揺れを使う", "Use the swing of another outfit")), recipe.feel && h("span", {}, label("body", recipe.feel)), recipe.feel && h("button", {type: "button", onclick: guard(() => swap({feel: undefined}))}, t("원래 흔들림으로", "元の揺れに戻す", "Own swing"))),
        ["chest", "hip", "flesh"].includes(hanging.kind) && h("p", {className: "soft"}, t("살의 흔들림은 줄이거나 끌 수 있습니다(-100%). 더 흔들리게 하려면 다른 공식 의상의 흔들림을 가져오세요. 크기를 바꿨다면 '몸과의 간격'으로 팔이 파고들지 않게 맞춥니다.", "肉の揺れは減らすか止められます(-100%)。もっと揺らすには別の公式衣装の揺れを使ってください。大きさを変えたら「体との間隔」で腕がめり込まないように合わせます。", "The flesh can swing less or not at all (-100%). For more, use the swing of another official outfit. After changing a size, set the distance so that the arms do not sink in.")),
        hanging.kind === "furisode" && h("p", {className: "soft"}, t("후리소데 소매는 3D 보기에서 움직이지 않고, 게임에서 바뀝니다.", "振袖は3D表示では動かず、ゲームで変わります。", "The 3D view does not move furisode sleeves; the game does.")),
        h("div", {className: "row"}, h("button", {type: "button", onclick: () => { recipe.sway = Object.fromEntries(Object.entries(recipe.sway).filter(([key]) => key !== name && (hanging.strand || !key.startsWith(name + "/")))); changed(); reshape(); draw(); }}, t("여기 원래대로", "ここを元に戻す", "Reset these")), h("button", {type: "button", onclick: () => { recipe.sway = {}; changed(); reshape(); draw(); }}, t("모두 원래대로", "すべて元に戻す", "Reset all"))),
        h("p", {className: "soft"}, t("전체와 하나씩 고른 부분의 값은 더해집니다. 화면 아래에서 동작을 고르면 흔들림을 바로 볼 수 있습니다.", "全体と個別の値は足し合わされます。画面の下で動作を選ぶと、揺れをすぐに確認できます。", "The numbers of All and of a single part add up. Choose a motion below the picture to see them sway."))]; }],
    measure: recipe.kind === "body" && [t("치수", "寸法", "Fit"), () => { const {measure} = recipe, apart = measure.chestLeft !== undefined || measure.chestRight !== undefined;
      const girth = (key, name, text) => slide(text, measure[name] ?? measure[key] ?? 0, [...limitOf(key), .005], value => (value > 0 ? "+" : "") + (value * 100).toFixed(1) + "%", value => { measure[name] = value; reshape(); });
      // The table of the idols' own bodies has a larger chest come with wider ribs, so the middle of the chest rises with it: this keeps it down, and tells the halves apart.
      const rows = key => key !== "chest" ? [girth(key, key, NAMES[key])] : [...(apart ? [["chestLeft", t("왼쪽 가슴", "左の胸", "Left side")], ["chestRight", t("오른쪽 가슴", "右の胸", "Right side")]] : [["chest", NAMES.chest]]).map(([name, text]) => girth("chest", name, text)),
        slide(t("가슴 주변까지", "胸のまわりまで", "The ribs with it"), measure.chestRibs ?? 1, [0, 1, .05], value => Math.round(value * 100) + "%", value => { measure.chestRibs = value; reshape(); }),
        h("div", {className: "chips"}, h("button", {type: "button", onclick: () => { if (apart) { delete measure.chestLeft; delete measure.chestRight; } else { measure.chestLeft = measure.chestRight = measure.chest ?? 0; } changed(); reshape(); draw(); }}, apart ? t("좌우 같이", "左右まとめて", "Both together") : t("좌우 따로", "左右べつべつ", "Each side apart"))),
        h("p", {className: "soft"}, t("가슴 주변까지를 0%로 하면 갈비뼈와 가슴 사이는 그대로 두고 가슴만 커집니다. 100%는 아이돌들의 몸이 실제로 다른 만큼 가슴 주변도 함께 따라갑니다.", "「胸のまわりまで」を0%にすると、肋骨と胸の間はそのままで胸だけ大きくなります。100%はアイドルたちの体が実際に違うぶんだけ、まわりも一緒に変わります。", "At 0% only the bust grows and the ribs and the middle stay; at 100% the ribs follow as the idols' own bodies really differ."))];
      return [h("p", {}, t(`둘레와 굵기, 길이를 바꿉니다. 옷이 몸에 맞지 않거나 겹칠 때도 씁니다.`, `周囲・太さ・長さを変えます。衣装が体に合わないときや重なるときにも使えます。`, `Change girths and lengths, also when an outfit does not sit well.`)), h("section", {className: "card"}, ...Object.keys(MEASURES).flatMap(rows)), h("button", {type: "button", onclick: () => { recipe.measure = {}; changed(); reshape(); draw(); }}, t("치수 원래대로", "寸法を元に戻す", "Reset measures"))]; }],
    size: [t("크기", "大きさ", "Size"), () => { const NAMED = {head: t("머리", "頭", "Head"), hand: t("손", "手", "Hands"), finger: t("손가락", "指", "Fingers"), foot: t("발", "足", "Feet"), toe: t("발가락", "つま先", "Toes"), arm: t("팔뚝", "前腕", "Forearms"), leg: t("종아리", "すね", "Shins")};
      const slider = (key, text) => slide(text, recipe.bone[key] ?? 0, [...SIZE, .01], value => (value > 0 ? "+" : "") + Math.round(value * 100) + "%", value => { if (!value && GROUPS[key]) delete recipe.bone[key]; else recipe.bone[key] = value; reshape(); }); // A part that was put back where it was leaves nothing behind; a bone that was chosen by name stays on the list.
      const taken = Object.keys(recipe.bone).filter(key => !GROUPS[key]), found = h("div", {className: "chips"});
      const list = () => { const rows = ownBones(model).filter(name => !(name in recipe.bone) && name.toLowerCase().includes(sought.trim().toLowerCase())), shown = rows.slice(0, 24);
        found.replaceChildren(...shown.map(name => h("button", {type: "button", onclick: () => { recipe.bone[name] = 0; changed(); draw(); }}, name)), rows.length > shown.length && h("span", {className: "soft"}, t(`…그리고 ${rows.length - shown.length}개. 이름을 적어 좁히세요.`, `…ほか${rows.length - shown.length}個。名前を書いて絞り込めます。`, `…and ${rows.length - shown.length} more. Type to narrow them.`))); };
      const search = h("input", {type: "search", value: sought, ariaLabel: t("뼈 이름 찾기", "ボーン名を探す", "Find a bone"), placeholder: t("뼈 이름", "ボーン名", "Bone name"), oninput: event => { sought = event.target.value; list(); }}); list();
      return [h("p", {}, t("뼈에 매달린 것까지 함께 커지고 작아집니다. 머리는 모자와 목둘레, 손은 장갑과 손가락, 발은 신발이 따라옵니다.", "ボーンにぶら下がっているものも一緒に大きく・小さくなります。頭は帽子と首回り、手は手袋と指、足は靴が付いてきます。", "What hangs under a bone grows and shrinks with it: a hat and the collar with the head, a glove and the fingers with a hand, a shoe with a foot.")),
        h("p", {className: "soft"}, recipe.kind === "body" ? t("얼굴과 머리카락은 다른 모델이라 이 의상에서는 바뀌지 않습니다. 머리 크기를 바꾸려면 머리 모드에서도 머리 뼈를 같은 만큼 바꾸세요.", "顔と髪は別のモデルなので、この衣装では変わりません。頭の大きさを変えるなら、髪のMODでも同じだけ変えてください。", "The face and the hair are models of their own, so this outfit does not change them. To resize the head, change the Head bone by the same amount in a hair mod too.")
          : t("머리 뼈를 바꾸면 머리카락 전체가 함께 바뀝니다.", "頭のボーンを変えると髪全体が一緒に変わります。", "Changing the Head bone changes the whole hair with it.")),
        h("section", {className: "card"}, ...Object.keys(GROUPS).filter(key => hasGroup(model, key)).map(key => slider(key, NAMED[key]))),
        taken.length > 0 && h("section", {className: "card"}, ...taken.map(name => h("div", {className: "row"}, h("div", {className: "grow"}, slider(name, name)), h("button", {type: "button", onclick: () => { delete recipe.bone[name]; changed(); reshape(); draw(); }}, t("빼기", "外す", "Remove"))))),
        h("section", {className: "card"}, h("p", {}, t("다른 뼈 하나씩 고르기", "ほかのボーンを一つずつ選ぶ", "Choose other bones one by one")), search, found),
        Object.keys(recipe.bone).length > 0 && h("button", {type: "button", onclick: () => { recipe.bone = {}; changed(); reshape(); draw(); }}, t("크기 원래대로", "大きさを元に戻す", "Reset sizes"))]; }],
    part: [t("부분 붙이기", "パーツ移植", "Add a part"), () => source ? chooser() : [h("p", {}, recipe.kind === "body" ? t("다른 의상에서 고른 부분을 이 옷에 붙입니다. 리본이나 치마의 흔들림도 함께 옵니다. 다른 아이돌의 옷이면 체형에 맞춥니다.", "別の衣装から選んだ部分をこの服に付けます。リボンやスカートの揺れも一緒に移ります。別のアイドルの服なら体型に合わせます。", "Puts a part of another outfit on this one. The sway of ribbons and skirts comes along, and a part of another idol's outfit is fitted.") : t("다른 머리에서 고른 부분을 이 머리에 붙입니다. 흔들림도 함께 옵니다.", "別の髪型から選んだ部分をこの髪に付けます。揺れも一緒に移ります。", "Puts a part of another hairstyle on this one, together with its sway.")),
      h("div", {className: "row"}, h("button", {type: "button", className: "main", disabled: recipe.grafts.length >= PARTS_MOST, onclick: () => elsewhere({title: recipe.kind === "body" ? t("부분을 가져올 의상", "部分を取る衣装", "Which outfit to take from") : t("부분을 가져올 머리", "部分を取る髪型", "Which hairstyle to take from"), only: row => row.asset !== recipe.asset, done: guard(row => openSource(row.asset))})}, recipe.kind === "body" ? t("다른 의상에서 고르기", "別の衣装から選ぶ", "Choose from another outfit") : t("다른 머리에서 고르기", "別の髪型から選ぶ", "Choose from another hairstyle"))), recipe.grafts.length >= PARTS_MOST && h("p", {className: "soft"}, t(`${PARTS_MOST}개까지 붙일 수 있습니다.`, `${PARTS_MOST}個まで付けられます。`, `Up to ${PARTS_MOST} parts can be added.`)),
      ...recipe.grafts.map(part => h("section", {className: "card"}, h("div", {className: "row"}, h("strong", {className: "grow"}, label(recipe.kind, part.asset)), h("button", {type: "button", className: "bad", onclick: takeOff(part)}, t("떼기", "外す", "Take off"))),
        ...Object.keys(PLACE).map(key => { const [low, high] = PLACE[key], turned = high === 180; return slide(PLACES[key], part.place[key] ?? 0, [low, high, turned ? 1 : .005], value => turned ? `${value}°` : key === "size" ? percent(value) : `${(value * 100).toFixed(1)}cm`, value => { part.place = {...part.place, [key]: value}; guard(put)(part, false); }, false, () => guard(put)(part, true)); }),
        h("button", {type: "button", disabled: !Object.values(part.place).some(Boolean), onclick: guard(async () => { part.place = {}; changed(); await put(part, true); draw(); })}, t("자리 원래대로", "位置を元に戻す", "Reset the place"))))]],
    cut: [t("메시 삭제", "メッシュ削除", "Delete mesh"), () => chooser()],
    model: [t("3D 파일", "3Dファイル", "3D file"), () => [h("p", {}, t("블렌더 같은 3D 프로그램에서 모양을 고칠 수 있습니다. 지금까지 고친 것이 모두 들어간 모델을 꺼냅니다.", "Blenderなどの3Dソフトで形を編集できます。これまでの編集をすべて含むモデルを取り出します。", "Change the shape in a 3D program such as Blender. The file holds the model with all edits so far.")),
      h("section", {className: "card"}, h("div", {className: "row"}, h("button", {type: "button", onclick: busy(() => takeOut("glb"))}, t("GLB로 꺼내기", "GLBで取り出す", "Export GLB")), h("button", {type: "button", onclick: busy(() => takeOut("fbx"))}, t("FBX로 꺼내기", "FBXで取り出す", "Export FBX")), h("button", {type: "button", className: "main", onclick: guard(async () => { const file = await choose(""); if (file && here === screen) await busy(() => putIn(file))(); })}, t("3D 파일 넣기", "3Dファイルを入れる", "Import a 3D file"))),
        h("p", {className: "soft"}, t("GLB와 바이너리 FBX를 넣을 수 있습니다. 뼈와 재질의 이름은 그대로 두세요. 점은 65,000개까지 됩니다. 뼈에 붙이지 않은 새 부분은 가장 가까운 옷을 따라 움직입니다.", "GLBとバイナリFBXを入れられます。ボーンとマテリアルの名前は変えないでください。頂点は65,000個まで。ボーンに付けていない新しい部分は、一番近い服に合わせて動きます。", "GLB and binary FBX files can be imported. Keep the names of bones and materials. Up to 65,000 points. New parts without bones move with the nearest cloth."))),
      recipe.baked && h("p", {}, t("이 모델은 3D 파일에서 왔습니다.", "このモデルは3Dファイルのものです。", "This model comes from a 3D file."), " ", h("button", {type: "button", onclick: guard(() => { images = {}; return swap({baked: undefined, colors: []}); })}, t("원래 모델로", "元のモデルに戻す", "Original model")))]],
    other: [recipe.kind === "body" ? t("다른 옷", "別の衣装", "Other outfit") : t("다른 머리", "別の髪型", "Other hair"), () => [h("p", {}, recipe.kind === "body" ? t("이 의상 자리에 다른 아이돌의 옷을 넣습니다. 입는 사람의 체형에 자동으로 맞춥니다.", "この衣装の代わりに別のアイドルの服を入れます。着る人の体型に自動で合わせます。", "Put another idol's outfit in place of this one. It is fitted to the wearer automatically.") : t("이 머리 자리에 다른 머리를 넣습니다.", "この髪型の代わりに別の髪型を入れます。", "Put another hairstyle in place of this one.")),
      recipe.donor && h("p", {}, h("strong", {}, label(recipe.kind, recipe.donor))), recipe.donor && recipe.kind === "body" && itemOf("body", recipe.donor)?.character !== person.id && h("p", {className: "soft"}, difference ? t("가슴·허리·엉덩이·다리의 둘레는 두 사람이 똑같이 가진 의상에서 재어 맞췄습니다.", "胸・ウエスト・ヒップ・脚の太さは、二人が同じ形で持つ衣装から測って合わせました。", "Chest, waist, hips and legs were measured on outfits that both own in the same cut.") : t("두 사람이 똑같이 가진 의상이 없어 뼈대에만 맞췄습니다. 둘레는 치수에서 맞추세요.", "二人が同じ形で持つ衣装がないため、骨格にだけ合わせました。太さは寸法で調整してください。", "The two own no outfit in the same cut, so it is fitted to the bones only. Use the Fit tab for the rest.")), h("div", {className: "row"}, h("button", {type: "button", onclick: () => elsewhere({title: t("넣을 옷 고르기", "入れる衣装を選ぶ", "Choose what to put on"), only: row => row.asset !== recipe.asset, done: guard(row => { images = {}; return swap({donor: row.asset, paint: undefined, colors: [], baked: undefined}); })})}, t("고르기", "選ぶ", "Choose")), recipe.donor && h("button", {type: "button", onclick: guard(() => { images = {}; return swap({donor: undefined, paint: undefined, colors: []}); })}, t("원래대로", "元に戻す", "Back to the original")))]],
  };
  /** One long step at a time, with a word about it on the picture. */
  const busy = (action, always) => guard(async () => { if (save.disabled && !always) return say(t("아직 불러오는 중입니다. 잠시 뒤에 다시 눌러 주세요.", "まだ読み込み中です。少し待ってからもう一度押してください。", "Still loading. Please try again in a moment.")); const word = hint.textContent, gone = hint.hidden; held = save.disabled = leave.disabled = true; hint.hidden = false; hint.textContent = t("처리하는 중…", "処理中…", "Working…"); try { await action(); } finally { held = save.disabled = leave.disabled = false; hint.textContent = word; hint.hidden = gone; remember(); } });
  async function takeOut(format) {
    const [[name, raw]] = await finish(), file = await work("exportModel", {raw, name, format}); await give(`${name}.${format}`, null, new Blob([file], {type: format === "glb" ? "model/gltf-binary" : "application/octet-stream"}));
  }
  async function putIn(file) {
    if (file.size > 96 * 1024 * 1024) throw new Error("mod_size_limit"); const [[, raw]] = await finish(), found = await work("importModel", {raw, file: new Uint8Array(await file.arrayBuffer())}), old = base, before = images;
    base = found.raw; images = {}; try { await swap({baked: true, donor: undefined, paint: undefined, colors: [], measure: {}, sway: {}, cut: {}, grafts: [], bone: {}}); } catch (error) { base = old; images = before; throw error; }
    for (const {texture: name, data, type} of found.pictures) { const texture = [...model.textures.values()].find(row => row.name === name), {pixels, alpha} = await readPicture(new Blob([data], {type}), texture), now = await pixelsOf(texture); let changed = false; for (let i = 0; i < pixels.length; i += 4) { if (!alpha) pixels[i + 3] = now[i + 3]; if (!changed && [0, 1, 2, 3].some(k => Math.abs(pixels[i + k] - now[i + k]) > 2)) changed = true; } if (!changed) continue;
      images[name] = pixels; view.setTexture(texture, pixels, texture.width, texture.height); const shade = pictures(model).find(row => row.base === texture)?.shade; if (shade) { images[shade.name] = await work("reshade", {next: pixels, base: now, shade: await pixelsOf(shade), size: {width: texture.width, height: texture.height}, own: {width: shade.width, height: shade.height}}); view.setTexture(shade, images[shade.name], shade.width, shade.height); } }
    tinted(); draw(); const strange = [...found.unknown.bones, ...found.unknown.materials]; say(t(`넣었습니다. 점 ${found.points.toLocaleString()}개, 삼각형 ${found.triangles.toLocaleString()}개입니다.`, `入れました。頂点${found.points.toLocaleString()}個、三角形${found.triangles.toLocaleString()}個です。`, `Done: ${found.points.toLocaleString()} points, ${found.triangles.toLocaleString()} triangles.`) + (strange.length ? " " + t("이 의상에 없는 이름이 있어 가장 비슷한 곳에 붙였습니다: ", "この衣装にない名前は近いものに付けました: ", "Names that this outfit does not have were matched to the nearest: ") + strange.slice(0, 5).join(", ") : ""));
  }

  let tab = "color", sought = ""; const draw = () => { if (!model) return; const focus = document.activeElement?.dataset?.tab; tabs.replaceChildren(...Object.entries(TABS).filter(([, row]) => row).map(([key, [text]]) => h("button", {type: "button", role: "tab", "data-tab": key, ariaSelected: String(key === tab), onclick: () => { turnTo(key); draw(); }}, text))); panel.replaceChildren(...TABS[tab][1]().filter(Boolean)); if (focus) tabs.querySelector(`[data-tab=${focus}]`)?.focus(); };
  view.ontap = (x, y) => { if (cutting() && model) return touch(x, y); if (tab !== "color" || !model || recipe.colors.length >= 8) return; const color = view.pick(x, y); if (!color) return; recipe.colors.push({from: color, to: color, range: .06}); tinted(); changed(); draw(); panel.querySelector("section:last-of-type input[type=color]")?.focus(); };

  /** The picture for the lists of the game, drawn from the model as it is now; null when nothing is left to draw. */
  function drawIcon() {
    const layers = recipe.kind === "body" ? ["body"] : ["hair", "face"]; actor.hang(recipe.kind === "body" ? .75 : 0); actor.finish(30); for (const [name, {model: part}] of actor.parts) view.poseLayer(name, part.meshes.map(mesh => actor.matrices(name, mesh))); view.setHead(...actor.facing("Head") ?? []);
    try { if (recipe.kind === "body") view.setTriangles("body", model.meshes.map(mesh => clothOnly(model, mesh))); const edge = ICON * 4, large = view.shot(layers, edge, .05, boxOf); return large && {size: ICON, pixels: sticker(large, edge)}; } finally { cut(); move(0, 12); }
  }
  /** The present picture with the present colours, as the file gets it without a new one. */
  async function oldIcon() { const name = Object.entries(neededFiles(recipe)).filter(([key]) => /thumb/i.test(key)).pop()[1], {pixels, width, height} = await work("thumb", {raw: (await original(name)).slice()}); if (recipe.colors.length) recolor(pixels, pixels, recipe.colors.map(colorRule)); return flip(pixels, width, height); }
  /** Whether the outfit no longer looks like its picture. */
  const reshaped = () => !!(recipe.baked || recipe.grafts.length || Object.keys(recipe.cut).length || evened.size || Object.keys(images).length || Object.values(recipe.sway).some(row => Math.abs(row.length ?? 0) > .05 || row.thick || row.flare) || Object.values(recipe.bone).some(Boolean));
  save.onclick = () => { if (pause) remember(); undo.disabled = redo.disabled = true; let icon = null; const picture = h("canvas", {width: ICON, height: ICON, className: "icon", role: "img", ariaLabel: t("게임 목록의 그림", "ゲームの一覧の画像", "Picture in the lists of the game")}), choices = h("div", {className: "chips"}), kinds = [["new", t("지금 모습으로 그리기", "今の見た目で描く", "Draw it as it is now")], ["old", t("원래 그림", "元の画像", "Original picture")]];
    const sketch = guard(async kind => { choices.replaceChildren(...kinds.map(([key, text]) => h("button", {type: "button", ariaPressed: String(key === kind), onclick: () => { recipe.icon = key; sketch(key); }}, text))); const pen = picture.getContext("2d"); icon = kind === "new" ? drawIcon() : null; const data = icon ? new ImageData(icon.pixels, icon.size, icon.size) : await oldIcon(); picture.width = data.width; picture.height = data.height; pen.putImageData(data, 0, 0); });
    const name = h("input", {type: "text", maxLength: 80, value: mod?.name ?? label(recipe.kind, recipe.asset), ariaLabel: t("모드 이름", "MODの名前", "Name of the mod")}), bar = h("progress", {max: 1, value: 0, hidden: true}), go = h("button", {type: "button", className: "main"}, t("저장하고 켜기", "保存してオンにする", "Save and turn on"));
    const hair = recipe.kind === "hair", WAYS = [[false, t("원래 것과 바꾸기", "元のものと入れ替える", "Replace the original")], [true, hair ? t("새 머리로 추가", "新しい髪型として追加", "Add as a new hair") : t("새 의상으로 추가", "新しい衣装として追加", "Add as a new outfit")]], ways = h("div", {className: "chips"}), about = h("p", {className: "soft"});
    const place = beside => { if (beside) recipe.beside = mark; else delete recipe.beside; ways.replaceChildren(...WAYS.map(([key, text]) => h("button", {type: "button", ariaPressed: String(key === beside), onclick: () => place(key)}, text)));
      about.textContent = beside ? t("원래 것은 그대로 두고 목록에 하나를 더합니다. 모드 이름이 게임 안의 이름이 됩니다. 앱을 다시 시작하면 나옵니다.", "元のものはそのままで、一覧に一つ追加します。MODの名前がゲーム内の名前になります。アプリを再起動すると出ます。", "The original stays, and the list gets one more. The name of the mod is its name in the game. It appears after the app is restarted.") + (state.beside ? "" : " " + VIEWING()) : t("이 의상이 나오는 모든 곳이 바뀝니다.", "この衣装が出るすべての場所で変わります。", "It changes everywhere in the game."); };
    const mark = recipe.beside ?? newMark(); place(!!recipe.beside);
    turnTo(null); tabs.replaceChildren(); panel.replaceChildren(h("section", {className: "card"}, h("p", {}, t("모드 이름", "MODの名前", "Name of the mod")), name, h("p", {}, t("게임에 넣는 방법", "ゲームへの入れ方", "How it goes into the game")), ways, about, item.thumb && h("p", {}, t("게임 목록의 그림", "ゲームの一覧の画像", "Picture in the lists of the game")), item.thumb && h("div", {className: "row"}, picture, choices), bar, h("div", {className: "row"}, go, h("button", {type: "button", onclick: () => { turnTo("color"); steps(); draw(); }}, t("더 고치기", "編集を続ける", "Keep editing"))))); if (item.thumb) sketch(recipe.icon ?? (reshaped() ? "new" : "old"));
    go.onclick = guard(async () => { go.disabled = save.disabled = leave.disabled = true; bar.hidden = false; try { const objects = await finish(share => { bar.value = share; }, icon), note = objects.note; await send("add", pack(name.value.trim() || recipe.asset, objects, note)); if (mod) await send("remove", {id: mod.id}); dirty = false; home(); say(t("저장했습니다.", "保存しました。", "Saved.")); } finally { go.disabled = save.disabled = leave.disabled = false; } }); };
  async function finish(progress, icon) {
    const files = await filesOf(recipe, recipe.baked && base);
    const objects = await work("build", {recipe, files, images, platform: state.platform, body: difference, bodies: await bodiesOf(recipe.grafts), icon}, progress), note = {...recipe, donor: recipe.donor, paint: recipe.paint}; if (Object.keys(images).length) { note.images = [...model.textures.values()].filter(texture => texture.block && /_(col|sdw|col_alp)$/.test(texture.name)).map(texture => texture.name); note.colors = []; note.paint = undefined; }
    objects.note = JSON.parse(JSON.stringify(recipe.baked ? {v: 1, kind: recipe.kind, asset: recipe.asset, baked: true, icon: recipe.icon, beside: recipe.beside} : note)); return objects; // A model from a 3D program is kept as the finished file.
  }
  await load(); draw(); remember(); Object.assign(window, {editorView: view});
}

async function start() {
  try { state = await (await ask("")).json(); if (!language) language = state.language; document.documentElement.lang = language; document.title = t("의상 모드", "衣装MOD", "Outfit mods"); show(h("p", {}, t("의상 목록을 읽는 중…", "衣装の一覧を読み込み中…", "Reading the outfits…"))); catalog = await (await ask("catalog")).json(); home(); }
  catch (error) { console.error(error); show(h("section", {className: "card"}, h("p", {}, explain(error)), h("button", {type: "button", onclick: start}, t("다시 시도", "再試行", "Try again")))); }
}
start();
