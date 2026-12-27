// SPDX-License-Identifier: AGPL-3.0-or-later
// Runs also where the page itself cannot: an old web view reads none of its scripts and would stay empty.
setTimeout(function () {
  var page = document.getElementById("page"); if (page.firstChild) return;
  var language = /[?&]lang=(ja|en)/.exec(location.search);
  page.textContent = !language ? "이 기기의 웹 화면이 오래되어 편집기를 열 수 없습니다. Android는 Play 스토어에서 ‘Android System WebView’를, iPhone·iPad는 iOS를 업데이트해 주세요."
    : language[1] === "ja" ? "この端末のWeb表示が古いため開けません。AndroidはPlayストアで「Android System WebView」を、iPhone・iPadはiOSを更新してください。"
    : "The web view of this device is too old for the editor. On Android update “Android System WebView” in the Play Store, on iPhone and iPad update iOS.";
}, 4000);
