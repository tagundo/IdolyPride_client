// SPDX-License-Identifier: AGPL-3.0-or-later
// Lets the settings page of the iOS app run in an ordinary browser: what the app does around the page happens here.
(() => {
  "use strict";
  const WORDS = {
    ko: {apply: "지금 적용 (서버 다시 시작)", waits: "저장한 변경은 서버를 다시 시작하면 적용됩니다. 게임 중인 기기는 잠시 통신 오류가 나며 다시 시도하면 이어집니다.", working: "다시 시작하는 중…",
         cancelled: "파일 선택을 취소했습니다.", failed: "서버에 닿지 않습니다. 잠시 후 다시 시도해 주세요.", unable: "NAS의 서버에서는 쓸 수 없는 기능입니다."},
    en: {apply: "Apply now (restart the server)", waits: "Saved changes apply when the server restarts. A device in play sees a connection error and goes on after trying again.", working: "Restarting…",
         cancelled: "No file was chosen.", failed: "The server cannot be reached. Please try again in a moment.", unable: "The server on a NAS does not offer this."},
    ja: {apply: "今すぐ適用（サーバーを再起動）", waits: "保存した変更はサーバーを再起動すると適用されます。プレイ中の端末は一時的に通信エラーになりますが、再試行すると続けられます。", working: "再起動しています…",
         cancelled: "ファイルの選択を取り消しました。", failed: "サーバーに接続できません。しばらくしてからもう一度お試しください。", unable: "NASのサーバーでは使えない機能です。"},
  };
  const words = () => WORDS[document.documentElement.lang] || WORDS.ko;
  const reply = (id, value) => window.idolyServerReply && window.idolyServerReply(id, {id, ...value});
  const fail = (id, message) => reply(id, {ok: false, error: {code: "nas", message}});
  const good = (id, result) => reply(id, {ok: true, result});
  let exporting = false, android = false;
  // The page speaks of the iOS game; this server may hold the files of the Android game.
  function rename() {
    if (!android) return;
    const walk = document.createTreeWalker(document.getElementById("panel-resources"), NodeFilter.SHOW_TEXT);
    while (walk.nextNode()) if (walk.currentNode.nodeValue.includes("iOS")) walk.currentNode.nodeValue = walk.currentNode.nodeValue.replaceAll("iOS", "Android");
  }
  const keep = name => { const link = document.createElement("a"); link.href = "download/" + encodeURIComponent(name); link.download = name; link.click(); };

  async function send(request) {
    const answer = await fetch("command", {method: "POST", headers: {"X-Idoly": "1", "Content-Type": "application/json"}, body: JSON.stringify(request)});
    if (!answer.ok) throw new Error(String(answer.status));
    const value = await answer.json(), result = value.result || {}, operation = result.resource_operation || result;
    if (request.action === "accounts_export" && result.download) keep(result.download);
    // The ZIP of the resources takes its time: the page keeps asking, and the file is fetched once it is ready.
    if (exporting && operation.download) { exporting = false; keep(operation.download); }
    if (request.action === "resources_export" && value.ok) exporting = !operation.download;
    if (operation.accepted === false) exporting = false;
    delete result.download; if (result.resource_operation) delete result.resource_operation.download;
    android = result.platform === "android"; delete result.platform; queueMicrotask(() => setTimeout(rename));
    return value;
  }

  function choose(request) {
    const field = document.createElement("input"), event = request.action === "accounts_preview" ? "account_import_progress" : "resource_import_progress";
    const told = (stage, copied, total) => window.idolyServerEvent({event, request_id: request.id, stage, copied_bytes: copied, total_bytes: total});
    field.type = "file"; field.accept = ".zip,application/zip";
    field.addEventListener("cancel", () => fail(request.id, words().cancelled));
    field.addEventListener("change", () => {
      const file = field.files[0], upload = new XMLHttpRequest(); // The only way a page learns how far an upload is.
      if (!file) { fail(request.id, words().cancelled); return; }
      told("copying", 0, file.size);
      upload.upload.addEventListener("progress", now => told("copying", Math.min(now.loaded, file.size), file.size));
      upload.addEventListener("error", () => fail(request.id, words().failed));
      upload.addEventListener("load", () => {
        if (upload.status !== 200) { fail(request.id, words().failed); return; }
        told("queued", file.size, file.size);
        send({...request, upload: JSON.parse(upload.responseText).upload}).then(value => reply(request.id, value), () => fail(request.id, words().failed));
      });
      upload.open("POST", "upload"); upload.setRequestHeader("X-Idoly", "1"); upload.send(file);
    });
    field.click();
  }

  function postMessage(request) {
    const {id, action} = request;
    if (action === "mods_open") { window.open("client/mods/app/?lang=" + (document.documentElement.lang || "ko") + "&size=" + (window.idolyTextSize || 100), "_blank"); good(id, {}); return; }
    if (action === "text_size") { try { localStorage.setItem("idoly.text", String(request.percent)); } catch (_) {} window.idolyTextSize = request.percent; good(id, {percent: request.percent}); return; }
    if (action === "diagnostics_copy") {
      const field = document.createElement("textarea"); // The clipboard proper needs https.
      field.value = request.text; document.body.append(field); field.select(); const done = document.execCommand("copy"); field.remove();
      if (done) good(id, {copied: true}); else fail(id, words().unable);
      return;
    }
    if (action === "resources_import" || action === "accounts_preview") { choose(request); return; }
    if (/^(mp4|official|launch)_/.test(action)) { setTimeout(() => fail(id, words().unable)); return; }
    send(request).then(value => reply(id, value), () => fail(id, words().failed));
  }

  try { window.idolyTextSize = Number(localStorage.getItem("idoly.text")) || 100; } catch (_) {}
  Object.defineProperty(window, "webkit", {value: {messageHandlers: {idolyServer: {postMessage}}}, configurable: true});

  const waits = document.getElementById("restart-notice"), box = document.createElement("div"), text = document.createElement("p"), apply = document.createElement("button");
  const show = () => { box.hidden = waits.hidden && !apply.disabled; text.textContent = words().waits; if (!apply.disabled) apply.textContent = words().apply; document.title = document.querySelector("h1").textContent + " · NAS"; };
  box.className = "nas notice"; apply.type = "button"; box.append(text, apply); document.querySelector(".overview").after(box);
  new MutationObserver(show).observe(waits, {attributes: true, attributeFilter: ["hidden"]});
  new MutationObserver(show).observe(document.documentElement, {attributes: true, attributeFilter: ["lang"]});
  apply.addEventListener("click", () => {
    apply.disabled = true; apply.textContent = words().working;
    send({id: 0, action: "nas_restart"}).catch(() => {}).then(() => { apply.disabled = false; show(); document.getElementById("refresh")?.click(); });
  });
  show();
})();
