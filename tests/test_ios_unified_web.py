"""Behavioral tests for the local settings page; no browser packages or network."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest


WEB = Path(__file__).resolve().parents[1] / "ios-unified" / "web"
NODE = shutil.which("node")


HARNESS = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const api = require(WEB + '/app.js');
const flush = async () => { for (let i = 0; i < 8; i++) await Promise.resolve(); };
class Target {
  constructor() { this.listeners = new Map(); }
  addEventListener(name, fn) { if (!this.listeners.has(name)) this.listeners.set(name, new Set()); this.listeners.get(name).add(fn); }
  removeEventListener(name, fn) { if (this.listeners.has(name)) this.listeners.get(name).delete(fn); }
  fire(name) { for (const fn of this.listeners.get(name) || []) fn({preventDefault() {}}); }
}
class Element extends Target {
  constructor(tag) {
    super(); this.textContent = ''; this.value = ''; this.checked = /\bchecked\b/.test(tag);
    this.disabled = /\bdisabled\b/.test(tag); this.hidden = /\bhidden\b/.test(tag); this.open = /\bopen\b/.test(tag); this.dataset = {}; this.attributes = {};
    this.type = (tag.match(/\btype="([^"]+)"/) || [,''])[1];
  }
  set innerHTML(_) { throw new Error('Untrusted data reached an HTML sink'); }
  setAttribute(name,value) { this.attributes[name]=String(value); }
  getAttribute(name) { return this.attributes[name] === undefined ? null : this.attributes[name]; }
  removeAttribute(name) { delete this[name]; delete this.attributes[name]; }
  replaceChildren(...nodes) { this.children=nodes; }
}
function environment(hidden = false) {
  const scope = new Target();
  const document = new Target();
  document.visibilityState = hidden ? 'hidden' : 'visible';
  document.documentElement = {dataset:{}};
  const elements = new Map();
  for (const match of fs.readFileSync(WEB + '/index.html', 'utf8').matchAll(/<[^>]+\bid="([^"]+)"[^>]*>/g)) elements.set(match[1], new Element(match[0]));
  elements.get('parallelism').value = '4';
  document.createElement = tag => new Element("<"+tag+">");
  document.getElementById = id => { assert.ok(elements.has(id), 'Real HTML element exists: ' + id); return elements.get(id); };
  const posted = [];
  scope.webkit = {messageHandlers: {idolyServer: {postMessage(value) { posted.push(JSON.parse(JSON.stringify(value))); }}}};
  let now = 0, sequence = 0;
  const tasks = new Map();
  const timers = {
    setTimeout(fn, delay) { const id = ++sequence; tasks.set(id, {fn, at: now + delay}); return id; },
    clearTimeout(id) { tasks.delete(id); }
  };
  async function tick(ms) {
    now += ms;
    for (let i = 0; i < 100; i++) {
      const next = [...tasks].find(([, task]) => task.at <= now);
      if (!next) return;
      tasks.delete(next[0]); next[1].fn(); await flush();
    }
    throw new Error('Unbounded timer loop');
  }
  function respond(request, result) { scope.idolyServerReply(request.id, {id: request.id, ok: true, result}); }
  async function visibility(hidden) { document.visibilityState = hidden ? 'hidden' : 'visible'; document.fire('visibilitychange'); await flush(); }
  return {scope, document, elements, posted, tasks, timers, tick, respond, visibility};
}
function status() {
  return {
    state: 'ready', running: true, restart_required: false,
    options: {schema: 1, media_mode: true, download_missing_resources: true, language: 'ko'},
    effective_options: {schema: 1, media_mode: true, download_missing_resources: true, language: 'ko'},
    runtime: {
      presentation: {settings: {schema: 1, revision: 1700000000001, custom_graphics: false, quality: 0, target_fps: 0, render_scale: 1.234, max_buffer_pixel: 2222, anti_aliasing: -1, shadow_resolution: 0, expand_photography: false}, client: {status: 'waiting'}},
      playback: {settings: {schema: 1, revision: 1700000000002, wait_for_orientation: true, mute_audience: false, live_view: 100}, client: {supported: true, applied: false}},
      media_options: {settings: {schema: 1, revision: 1700000000003, hide_video_mv: false, mv_sort: 'recent', outfit_sort: 'original'}},
      resource_library: {catalogs: {ios: {object_count: 5, total_bytes: 10240}}, job: null},
      client_diagnostics: {summary: '게임 진단 대기 중'}, logs: []
    }
  };
}

function savedStatus(request, base = status()) {
  const result=JSON.parse(JSON.stringify(base));
  if(request.action==='save_options') {
    result.options={schema:1,media_mode:request.media_mode,download_missing_resources:request.download_missing_resources,
      language:request.language,interface_language:request.interface_language};
    result.restart_required=true;
  } else {
    const slot={save_presentation:'presentation',save_playback:'playback',save_media:'media_options'}[request.action];
    assert.ok(slot,'Expected a real save command');
    result.runtime[slot].settings={...request.settings,revision:request.settings.revision+1};
  }
  return result;
}
"""


def run_js(body: str) -> None:
    if NODE is None:
        pytest.skip("Node.js is required for the bundled JavaScript behavior checks")
    program = "const WEB = " + json.dumps(str(WEB)) + ";\n" + HARNESS
    program += "\nlet bodyCompleted = false;\nprocess.on('beforeExit', () => { if (!bodyCompleted) { console.error('Async test body did not complete'); process.exitCode = 1; } });\n"
    program += "(async () => {\n" + body + "\n})().then(() => { bodyCompleted = true; }, error => { bodyCompleted = true; console.error(error); process.exitCode = 1; });\n"
    subprocess.run([NODE, "--unhandled-rejections=strict", "-e", program], check=True, timeout=15, capture_output=True, text=True)


def test_bridge_rejects_paths_unknown_actions_and_invalid_downloads() -> None:
    run_js(r"""
const env = environment();
const bridge = api.createBridge(env.scope, env.timers);
for (const [action, payload] of [
  ['run', {}], ['status', {path: '/private/file'}],
  ['resources_import', {path: '/private/file.zip'}],
  ['resources_export', {path: '/private/file.zip'}],
  ['resources_download', {platform: 'android', parallelism: 4}],
  ['resources_download', {parallelism: 9}],
  ['resources_download', {parallelism: '4'}],
  ['resources_cancel', {job_id: '../other'}],
  ['save_interface_language', {}],
  ['save_interface_language', {interface_language: 'fr'}],
  ['save_interface_language', {interface_language: true}],
  ['save_interface_language', {interface_language: 'en', language: 'ja'}],
  ['save_interface_language', {interface_language: 'en', media_mode: false}],
  ['save_playback', {settings: {schema: 1, revision: 0, wait_for_orientation: 'false', mute_audience: false, live_view: 100}}],
  ['save_playback', {settings: {schema: 1, revision: 0, wait_for_orientation: true}}],
  ['save_playback', {settings: {schema: 1, revision: 0, wait_for_orientation: true, mute_audience: 0, live_view: 100}}],
  ['save_playback', {settings: {schema: 1, revision: 0, wait_for_orientation: true, mute_audience: false, live_view: 9}}],
  ['save_playback', {settings: {schema: 1, revision: 0, wait_for_orientation: true, mute_audience: false, live_view: 120.5}}]
]) await assert.rejects(bridge.request(action, payload));
assert.equal(env.posted.length, 0);
const importRequest = bridge.request('resources_import');
assert.deepEqual(env.posted[0], {id: 1, action: 'resources_import'});
env.respond(env.posted[0], {cancelled: true});
await importRequest;
bridge.dispose();
assert.equal(env.tasks.size, 0);
""")


def test_bridge_ignores_mismatched_stale_and_repeated_replies() -> None:
    run_js(r"""
const env = environment();
const bridge = api.createBridge(env.scope, env.timers);
let received = false;
const first = bridge.request('status').then(result => { received = result.marker; });
const request = env.posted[0];
env.scope.idolyServerReply(request.id, {id: request.id + 1, ok: true, result: {marker: 'wrong'}});
env.scope.idolyServerReply('1', {id: request.id, ok: true, result: {marker: 'wrong'}});
await flush();
assert.equal(received, false);
env.respond(request, {marker: 'first'});
await first;
assert.equal(received, 'first');
const second = bridge.request('status');
const secondID = env.posted[1].id;
env.respond(request, {marker: 'replayed'});
env.scope.idolyServerReply(secondID, {id: secondID, ok: false, error: {message: '실패 확인'}});
await assert.rejects(second, /실패 확인/);
const abandoned = bridge.request('status');
const rejectAbandoned = assert.rejects(abandoned, /숨겨/);
bridge.suspend();
await rejectAbandoned;
assert.equal(env.tasks.size, 0);
bridge.resume();
const fresh = bridge.request('status');
assert.ok(env.posted.at(-1).id > secondID);
env.respond(env.posted[2], {marker: 'hidden old reply'});
env.respond(env.posted.at(-1), {marker: 'fresh'});
assert.deepEqual(await fresh, {marker: 'fresh'});
bridge.dispose();
""")


def test_bridge_bounds_pending_requests_and_times_out_without_accepting_late_reply() -> None:
    run_js(r"""
const env = environment();
const bridge = api.createBridge(env.scope, env.timers);
const requests = Array.from({length: 16}, () => bridge.request('status').catch(error => error.message));
await assert.rejects(bridge.request('status'), /진행 중/);
assert.equal(env.posted.length, 16);
await env.tick(20000);
assert.ok((await Promise.all(requests)).every(value => value.includes('지연')));
assert.equal(env.tasks.size, 0);
const fresh = bridge.request('status');
env.respond(env.posted[0], {marker: 'late'});
env.respond(env.posted.at(-1), {marker: 'current'});
assert.equal((await fresh).marker, 'current');
bridge.dispose();
""")


def test_ui_stops_all_work_when_hidden_and_releases_callbacks_on_close() -> None:
    run_js(r"""
const env = environment(true);
const app = api.createSettingsApp(env.scope, env.document, env.timers);
await env.tick(60000);
assert.equal(env.posted.length, 0);
assert.equal(env.tasks.size, 0);
await env.visibility(false);
assert.equal(env.posted.length, 1);
env.respond(env.posted[0], status());
await flush();
assert.equal(env.elements.get('wait_for_orientation').checked, true);
assert.equal(env.elements.get('playback-fields').disabled, false);
await env.tick(4000);
assert.equal(env.posted.length, 2);
await env.visibility(true);
assert.equal(env.tasks.size, 0);
const count = env.posted.length;
env.respond(env.posted.at(-1), {...status(), state: 'failed'});
await env.tick(60000);
assert.equal(env.posted.length, count);
assert.equal(env.elements.get('server-state').textContent, '실행 중');
await env.visibility(false);
assert.equal(env.posted.length, count + 1);
env.respond(env.posted.at(-1), status());
await flush();
env.scope.fire('pagehide');
assert.equal(env.tasks.size, 0);
assert.equal(env.scope.idolyServerReply, undefined);
assert.equal(env.scope.idolyServerEvent, undefined);
await env.visibility(false);
await env.tick(60000);
assert.equal(env.posted.length, count + 1);
app.dispose();
""")


def test_ui_preserves_saved_values_dirty_edits_and_ignores_pre_save_status_reply() -> None:
    run_js(r"""
const env = environment();
const app = api.createSettingsApp(env.scope, env.document, env.timers);
const current = status();
env.respond(env.posted[0], current);
await flush();
assert.equal(env.elements.get('render_scale').value, '1.234');
assert.equal(env.elements.get('max_buffer_pixel').value, '2222');
env.elements.get('quality').value = '40';
env.elements.get('presentation-form').fire('change');
await env.tick(4000);
env.respond(env.posted.at(-1), current);
await flush();
assert.equal(env.elements.get('quality').value, '40', 'Polling keeps unsaved edits');
await env.tick(4000);
const oldStatus = env.posted.at(-1);
env.elements.get('presentation-form').fire('submit');
const save = env.posted.at(-1);
assert.equal(save.action, 'save_presentation');
assert.deepEqual(save.settings, {...current.runtime.presentation.settings, quality: 40});
const saved = status();
saved.runtime.presentation.settings = {...save.settings, revision: save.settings.revision + 1};
env.respond(save, saved);
await flush();
env.respond(oldStatus, current);
await flush();
assert.equal(env.elements.get('quality').value, '40');
env.elements.get('wait_for_orientation').checked = false;
env.elements.get('playback-form').fire('change');
env.elements.get('playback-form').fire('submit');
const playback = env.posted.at(-1);
assert.deepEqual(playback.settings, {...current.runtime.playback.settings, wait_for_orientation: false});
const savedPlayback = status();
savedPlayback.runtime.playback.settings = {...playback.settings, revision: playback.settings.revision + 1};
env.respond(playback, savedPlayback);
await flush();
assert.equal(env.elements.get('wait_for_orientation').checked, false);
app.dispose();
""")


def test_ui_options_and_media_keep_boot_values_until_next_launch() -> None:
    run_js(r"""
const env = environment();
const app = api.createSettingsApp(env.scope, env.document, env.timers);
const initial = status();
env.respond(env.posted[0], initial);
await flush();
env.elements.get('media_mode').checked = false;
env.elements.get('download_missing_resources').checked = false;
env.elements.get('language').value = 'en';
env.elements.get('options-form').fire('change');
env.elements.get('options-form').fire('submit');
const options = env.posted.at(-1);
assert.deepEqual(options, {id: options.id, action: 'save_options', media_mode: false, download_missing_resources: false, experimental_main_live: false, language: 'en', interface_language: 'system'});
const saved = status();
saved.options = {schema: 1, media_mode: false, download_missing_resources: false, language: 'en'};
saved.restart_required = true;
env.respond(options, saved);
await flush();
assert.equal(env.elements.get('restart-notice').hidden, false);
assert.match(env.elements.get('effective-options').textContent, /한국어/);
assert.equal(env.elements.get('language').value, 'en');
env.elements.get('hide_video_mv').checked = true;
env.elements.get('mv_sort').value = 'old';
env.elements.get('outfit_sort').value = 'title';
env.elements.get('media-form').fire('change');
env.elements.get('media-form').fire('submit');
const media = env.posted.at(-1);
assert.deepEqual(media.settings, {...initial.runtime.media_options.settings, hide_video_mv: true, mv_sort: 'old', outfit_sort: 'title'});
env.respond(media, saved);
await flush();
app.dispose();
""")


def test_live_switch_is_off_by_default_and_autosaves_with_the_other_options() -> None:
    run_js(r"""
const env = environment();
const app = api.createSettingsApp(env.scope, env.document, env.timers);
const loaded = status(); loaded.options.experimental_main_live = false; loaded.effective_options.experimental_main_live = false;
env.respond(env.posted[0], loaded); await flush();
const input = env.elements.get('experimental_main_live');
assert.equal(input.checked, false);
assert.match(env.elements.get('effective-options').textContent, /라이브 실험 꺼짐$/);
input.checked = true; input.fire('change'); await env.tick(1000);
const saving = env.posted.find(request => request.action === 'save_options');
assert.equal(saving.experimental_main_live, true); assert.equal(saving.media_mode, true);
const saved = status(); saved.options.experimental_main_live = true; saved.restart_required = true;
env.respond(saving, saved); await flush();
assert.equal(input.checked, true);
assert.equal(env.elements.get('restart-notice').hidden, false);
app.dispose();
""")


def test_native_action_list_passes_exactly_what_the_page_sends_and_the_server_accepts() -> None:
    """The only native gate on this route; the Simulator probe calls the server directly."""
    root = WEB.parents[1]
    gate = (root / "ios-unified/native/IdolySettings.m").read_text().split("NSSet *actions = [NSSet setWithArray:@[", 1)[1]
    native = set(re.findall(r'@"(\w+)"', gate.split("]];", 1)[0]))
    page = (WEB / "app.js").read_text().split("function validRequest(action, payload) {", 1)[1].split("\n  }\n", 1)[0]
    sent = set(re.findall(r'action === "(\w+)"', page))
    for names in re.findall(r"\[([^\[\]]*)\]\.includes\(action\)", page):
        sent.update(re.findall(r'"(\w+)"', names))
    host = (root / "src/idoly_local/ios_host.py").read_text().split("def _dispatch(self, value):", 1)[1]
    accepted = set(re.findall(r'"(\w+)": (?:set\(\)|\{)', host.split("if action not in fields", 1)[0]))
    assert {"live_engine_check", "status", "save_options", "accounts_create", "resources_export"} <= native & sent & accepted
    # These four are answered natively before the list is read.
    assert sent - native == {"launch_settings_barrier", "diagnostics_copy", "mods_open", "text_size"} and native <= sent
    assert accepted <= native and all(name.startswith("mp4_") for name in native - accepted)


def test_live_engine_state_is_honest_and_the_check_is_explicit() -> None:
    run_js(r"""
const env = environment(); env.scope.navigator = {language: 'ko-KR'};
const app = api.createSettingsApp(env.scope, env.document, env.timers);
const show = async engine => { const value = status(); value.live_engine = engine;
  env.elements.get('refresh').fire('click'); await flush();
  env.respond(env.posted.filter(request => request.action === 'status').at(-1), value); await flush(); };
const label = env.elements.get('live-engine-state'), button = env.elements.get('live-engine-check');
env.respond(env.posted[0], status()); await flush();
assert.equal(button.disabled, true);
await show({included: false, state: 'not_loaded', verified: null, reason: null});
assert.match(label.textContent, /엔진이 없습니다/);
await show({included: true, state: 'not_loaded', verified: null, reason: null});
assert.match(label.textContent, /첫 라이브를 시작할 때/); assert.equal(button.disabled, false);
assert.equal(env.posted.some(request => request.action === 'live_engine_check'), false);
button.fire('click'); await flush();
const request = env.posted.at(-1);
assert.deepEqual(request, {id: request.id, action: 'live_engine_check'});
assert.equal(button.disabled, true); assert.match(label.textContent, /확인하고 있습니다/);
env.respond(request, {included: true, state: 'loaded', verified: true, reason: null, native: {large: 'NATIVE'}}); await flush();
assert.match(label.textContent, /이 기기에서 동작합니다/); assert.equal(button.disabled, false);
await show({included: true, state: 'failed', verified: null, reason: 'code signature <b>invalid</b>'});
assert.match(label.textContent, /사용하지 못했습니다.*<b>invalid/);
for (const language of ['en', 'ja']) for (const source of ['메인 라이브 실험 기능 사용', '계산 엔진 확인',
    '이 앱에는 라이브 계산 엔진이 없습니다. 라이브 시작만 사용할 수 없습니다.', '라이브 계산 엔진이 이 기기에서 동작합니다.'])
  assert.notEqual(api.translateUI(source, language), source);
app.dispose();
""")


def test_ui_native_files_actions_progress_and_cancel_use_fixed_host_payloads() -> None:
    run_js(r"""
const env = environment();
const app = api.createSettingsApp(env.scope, env.document, env.timers);
env.respond(env.posted[0], status());
await flush();
for (const action of ['import', 'export']) {
  env.elements.get('resources-' + action).fire('click');
  const request = env.posted.at(-1);
  assert.deepEqual(request, {id: request.id, action: 'resources_' + action});
  env.respond(request, {cancelled: true});
  await flush();
  env.respond(env.posted.at(-1), status());
  await flush();
}
env.elements.get('parallelism').value = '8';
env.elements.get('resources-download').fire('click');
const download = env.posted.at(-1);
assert.deepEqual(download, {id: download.id, action: 'resources_download', parallelism: 8});
env.respond(download, {job_id: 'safe-job'});
await flush();
const active = status();
active.runtime.resource_library.job = {job_id: 'safe-job', action: 'download', state: 'running', total_files: 10, verified_files: 3, total_bytes: 10000, verified_bytes: 3000, received_bytes: 2000, parallelism: 8, phase_active_files: {receiving: 2, checking: 1}};
env.respond(env.posted.at(-1), active);
await flush();
assert.equal(env.elements.get('resource-progress').value, 3);
assert.equal(env.elements.get('resource-progress').max, 10);
assert.equal(env.elements.get('resources-download').disabled, true);
assert.equal(env.elements.get('resources-import').disabled, true);
assert.equal(env.elements.get('resources-cancel').disabled, false);
assert.match(env.elements.get('resource-detail').textContent, /동시 8개/);
env.elements.get('resources-cancel').fire('click');
const cancel = env.posted.at(-1);
assert.deepEqual(cancel, {id: cancel.id, action: 'resources_cancel', job_id: 'safe-job'});
env.respond(cancel, {state: 'cancelling'});
await flush();
app.dispose();
""")


def test_ui_archive_stays_busy_until_completion_and_reports_late_failure() -> None:
    run_js(r"""
const env = environment();
const app = api.createSettingsApp(env.scope, env.document, env.timers);
env.respond(env.posted[0], status());
await flush();
env.elements.get('resources-export').fire('click');
env.respond(env.posted.at(-1), {accepted: true, ready: false, output_path: '/private/exports/approved.zip', job: null});
await flush();
assert.match(env.elements.get('message').textContent, /준비하고/);
const preparing = status();
preparing.resource_operation = {accepted: true, ready: false, job: null};
env.respond(env.posted.at(-1), preparing);
await flush();
assert.equal(env.elements.get('resources-import').disabled, true);
assert.equal(env.elements.get('resources-download').disabled, true);
assert.equal(env.elements.get('resources-cancel').disabled, true);
env.scope.idolyServerEvent({event: 'resource_result', accepted: false, ready: false, error: {code: 'archive_failed'}});
assert.equal(env.elements.get('message').dataset.error, 'true');
assert.match(env.elements.get('message').textContent, /마치지 못/);
env.respond(env.posted.at(-1), status());
await flush();
assert.equal(env.elements.get('resources-export').disabled, false);
assert.ok(!env.elements.get('message').textContent.includes('/private'));
app.dispose();
""")


def test_ui_treats_server_strings_as_text_and_renders_startup_without_runtime() -> None:
    run_js(r"""
const env = environment();
const app = api.createSettingsApp(env.scope, env.document, env.timers);
const malicious = '<img src=x onerror="globalThis.compromised=true">';
env.respond(env.posted[0], {state: 'failed', running: false, options: status().options, runtime: null, last_error: malicious});
await flush();
assert.equal(env.elements.get('server-summary').textContent, malicious);
assert.equal(env.elements.get('options-fields').disabled, true);
assert.equal(env.elements.get('presentation-fields').disabled, true);
const ready = status();
ready.runtime.logs = [malicious];
ready.runtime.client_diagnostics.summary = malicious;
env.scope.idolyServerEvent({event: 'ready', status: ready});
assert.equal(env.elements.get('diagnostic-summary').textContent, malicious);
assert.ok(env.elements.get('diagnostics').textContent.includes(malicious));
env.scope.idolyServerEvent({event: 'log', message: malicious});
assert.equal(globalThis.compromised, undefined);
assert.equal(env.posted.length, 1);
env.scope.idolyServerEvent({event: 'error', status: {state: 'failed', running: false, options: ready.options, runtime: {running: false}}});
assert.equal(env.elements.get('presentation-fields').disabled, true);
assert.equal(env.elements.get('playback-fields').disabled, true);
app.dispose();
""")


def test_page_has_only_bundled_scripts_and_no_network_or_html_sinks() -> None:
    html = (WEB / "index.html").read_text()
    javascript = (WEB / "app.js").read_text()
    assert 'connect-src \'none\'' in html
    assert 'script-src \'self\'' in html
    assert 'src="app.js"' in html
    assert 'href="styles.css"' in html
    assert not any(value in javascript for value in ("innerHTML", "insertAdjacentHTML", "eval(", "fetch(", "XMLHttpRequest", "setInterval("))
    assert not any(value in html for value in ("https://", "http://", "<img", "onclick="))


def test_graphics_presets_keep_custom_values_and_save_upper_supported_choices() -> None:
    run_js(r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
env.respond(env.posted[0],status()); await flush();
assert.equal(env.elements.get('render_scale').value,'1.234');
assert.equal(env.elements.get('render_scale_preset').value,'custom');
assert.equal(env.elements.get('max_buffer_pixel').value,'2222');
env.elements.get('render_scale_preset').value='2'; env.elements.get('render_scale_preset').fire('change');
const first=env.posted.at(-1); assert.equal(first.action,'save_presentation'); assert.equal(first.settings.render_scale,2);
env.elements.get('max_buffer_pixel_preset').value='4096'; env.elements.get('max_buffer_pixel_preset').fire('change');
assert.equal(env.elements.get('presentation-fields').disabled,false,'Saving does not prevent a newer edit');
assert.equal(env.posted.filter(item=>item.action==='save_presentation').length,1);
const firstSaved=savedStatus(first); env.respond(first,firstSaved); await flush();
const latest=env.posted.at(-1);
assert.equal(latest.action,'save_presentation'); assert.equal(latest.settings.render_scale,2); assert.equal(latest.settings.max_buffer_pixel,4096);
env.respond(latest,savedStatus(latest,firstSaved)); await flush();
env.elements.get('render_scale').value='1.875'; env.elements.get('render_scale').fire('input');
assert.equal(env.elements.get('render_scale_preset').value,'custom');
const count=env.posted.filter(item=>item.action==='save_presentation').length;
await env.tick(599); assert.equal(env.posted.filter(item=>item.action==='save_presentation').length,count);
env.elements.get('render_scale').fire('blur'); const custom=env.posted.at(-1);
assert.equal(custom.action,'save_presentation'); assert.equal(custom.settings.render_scale,1.875);
env.respond(custom,savedStatus(custom)); await flush(); app.dispose();
""")


def test_interface_language_is_available_before_ready_without_overwriting_game_options() -> None:
    run_js(r"""
const env = environment();
env.scope.navigator = {language: 'en-US'};
const app = api.createSettingsApp(env.scope, env.document, env.timers);
assert.equal(env.elements.get('interface_language').disabled, false);
assert.equal(env.elements.get('interface_language').value, 'system');
const initialStatus = env.posted[0];
env.elements.get('interface_language').value = 'ja';
env.elements.get('interface_language').fire('change');
const interfaceRequest = env.posted.at(-1);
assert.deepEqual(interfaceRequest, {id: interfaceRequest.id, action: 'save_interface_language', interface_language: 'ja'});
assert.equal(env.posted.filter(request => request.action === 'save_options').length, 0);
assert.equal(env.elements.get('interface_language').disabled, false);
env.respond(interfaceRequest, {interface_language: 'ja'});
await flush();
env.respond(initialStatus, status());
await flush();
assert.equal(env.elements.get('interface_language').value, 'ja');
assert.equal(env.elements.get('language').value, 'ko');
assert.equal(env.elements.get('media_mode').checked, true);
assert.equal(env.elements.get('download_missing_resources').checked, true);
env.elements.get('options-form').fire('submit');
const request = env.posted.at(-1);
assert.deepEqual(request, {id: request.id, action: 'save_options', media_mode: true,
  download_missing_resources: true, experimental_main_live: false, language: 'ko', interface_language: 'ja'});
const saved = status(); saved.options.interface_language = 'ja';
env.respond(request, saved);
await flush();
assert.equal(env.elements.get('interface_language').value, 'ja');
assert.equal(env.elements.get('server-state').textContent, api.translateUI('실행 중', 'ja'));
app.dispose();
""")


def test_saved_interface_language_overrides_device_and_preserves_unsaved_graphics() -> None:
    run_js(r"""
const env=environment(); env.scope.navigator={languages:['ja-JP'],language:'ja-JP'};
const app=api.createSettingsApp(env.scope,env.document,env.timers);
const ready=status(); ready.options.interface_language='en';
env.respond(env.posted[0],ready); await flush();
env.elements.get('render_scale').value='1.875'; env.elements.get('render_scale').fire('input');
env.elements.get('media_mode').checked=false; env.elements.get('download_missing_resources').checked=false;
env.elements.get('language').value='ja'; env.elements.get('options-form').fire('change');
env.elements.get('interface_language').value='ko'; env.elements.get('interface_language').fire('change');
const interfaceRequest=env.posted.at(-1); assert.equal(interfaceRequest.action,'save_interface_language');
env.respond(interfaceRequest,{interface_language:'ko'}); await flush();
await env.tick(600); const graphics=env.posted.at(-1);
assert.equal(graphics.action,'save_presentation'); assert.equal(graphics.settings.render_scale,1.875);
const graphicsSaved=savedStatus(graphics,ready); env.respond(graphics,graphicsSaved); await flush();
await env.tick(4000); const poll=env.posted.at(-1); assert.equal(poll.action,'status');
env.respond(poll,graphicsSaved); await flush();
assert.equal(env.elements.get('interface_language').value,'ko');
assert.equal(env.elements.get('media_mode').checked,false);
assert.equal(env.elements.get('download_missing_resources').checked,false);
assert.equal(env.elements.get('language').value,'ja');
assert.equal(env.elements.get('render_scale').value,'1.875');
assert.equal(env.posted.filter(request=>request.action==='save_options').length,0);
env.elements.get('options-form').fire('submit'); const options=env.posted.at(-1);
assert.equal(options.interface_language,'ko'); assert.equal(options.language,'ja');
env.respond(options,savedStatus(options,graphicsSaved)); await flush();
assert.equal(env.elements.get('render_scale').value,'1.875');
app.dispose();
assert.equal(api.resolveInterfaceLanguage('system',{languages:['en-GB']}),'en');
assert.equal(api.resolveInterfaceLanguage('system',{language:'ja_JP'}),'ja');
assert.equal(api.resolveInterfaceLanguage('system',{language:'fr-FR'}),'en');
assert.equal(api.translateUI('<img src=x onerror=malicious>','ja'),'<img src=x onerror=malicious>');
""")


def test_interface_language_keeps_latest_choice_when_acknowledgements_and_status_arrive_out_of_order() -> None:
    run_js(r"""
const env = environment();
const app = api.createSettingsApp(env.scope, env.document, env.timers);
const initial = status(); initial.options.interface_language = 'ko';
env.respond(env.posted[0], initial); await flush();
await env.tick(4000);
const oldPoll = env.posted.at(-1); assert.equal(oldPoll.action, 'status');
env.elements.get('interface_language').value = 'ja';
env.elements.get('interface_language').fire('change');
const japanese = env.posted.at(-1);
env.elements.get('interface_language').value = 'en';
env.elements.get('interface_language').fire('change');
const english = env.posted.at(-1);
assert.deepEqual(japanese, {id: japanese.id, action: 'save_interface_language', interface_language: 'ja'});
assert.deepEqual(english, {id: english.id, action: 'save_interface_language', interface_language: 'en'});
assert.notEqual(japanese.id, english.id);
assert.equal(env.elements.get('server-state').textContent, api.translateUI('실행 중', 'en'));
env.respond(english, {options: {...initial.options, interface_language: 'en'}}); await flush();
env.respond(japanese, {interface_language: 'ja'}); await flush();
env.respond(oldPoll, initial); await flush();
env.scope.idolyServerEvent({event: 'status', status: initial});
assert.equal(env.elements.get('interface_language').value, 'en');
assert.equal(env.elements.get('server-state').textContent, api.translateUI('실행 중', 'en'));
assert.equal(env.posted.filter(request => request.action === 'save_options').length, 0);
app.dispose();
""")


def test_interface_language_survives_an_older_game_options_save_reply() -> None:
    run_js(r"""
const env = environment();
const app = api.createSettingsApp(env.scope, env.document, env.timers);
const initial = status(); initial.options.interface_language = 'ko';
env.respond(env.posted[0], initial); await flush();
env.elements.get('language').value = 'ja';
env.elements.get('options-form').fire('change');
env.elements.get('options-form').fire('submit');
const options = env.posted.at(-1); assert.equal(options.action, 'save_options');
assert.equal(options.interface_language, 'ko');
env.elements.get('interface_language').value = 'en';
env.elements.get('interface_language').fire('change');
const interfaceRequest = env.posted.at(-1);
assert.equal(interfaceRequest.action, 'save_interface_language');
env.respond(interfaceRequest, {interface_language: 'en'}); await flush();
const saved = status(); saved.options = {...initial.options, language: 'ja'};
env.respond(options, saved); await flush();
assert.equal(env.elements.get('interface_language').value, 'en');
assert.equal(env.elements.get('server-state').textContent, api.translateUI('실행 중', 'en'));
assert.equal(env.elements.get('language').value, 'ja');
env.elements.get('media_mode').checked = false;
env.elements.get('options-form').fire('change');
env.elements.get('options-form').fire('submit');
const subsequent = env.posted.at(-1);
assert.equal(subsequent.interface_language, 'en');
assert.equal(subsequent.language, 'ja');
assert.equal(subsequent.media_mode, false);
app.dispose();
""")


def test_interface_language_failures_and_timeouts_do_not_revert_choice_or_dirty_game_options() -> None:
    run_js(r"""
const env = environment();
const app = api.createSettingsApp(env.scope, env.document, env.timers);
const initial = status(); initial.options.interface_language = 'en';
env.respond(env.posted[0], initial); await flush();
env.elements.get('language').value = 'ja';
env.elements.get('options-form').fire('change');
env.elements.get('interface_language').value = 'ko';
env.elements.get('interface_language').fire('change');
const failed = env.posted.at(-1);
env.scope.idolyServerReply(failed.id, {id: failed.id, ok: false, error: {message: 'Interface preference could not be saved'}});
await flush();
env.scope.idolyServerEvent({event: 'status', status: initial});
assert.equal(env.elements.get('interface_language').value, 'ko');
assert.equal(env.elements.get('language').value, 'ja');
assert.equal(env.elements.get('server-state').textContent, '실행 중');
env.elements.get('interface_language').value = 'ja';
env.elements.get('interface_language').fire('change');
const timedOut = env.posted.at(-1);
await env.tick(20000);
env.respond(timedOut, {interface_language: 'en'}); await flush();
env.scope.idolyServerEvent({event: 'status', status: initial});
assert.equal(env.elements.get('interface_language').value, 'ja');
assert.equal(env.elements.get('language').value, 'ja');
assert.equal(env.elements.get('server-state').textContent, api.translateUI('실행 중', 'ja'));
assert.equal(env.posted.filter(request => request.action === 'save_options').length, 0);
app.dispose();
""")


def test_interface_language_late_replies_cannot_repaint_hidden_or_disposed_page() -> None:
    run_js(r"""
const env = environment();
const app = api.createSettingsApp(env.scope, env.document, env.timers);
const initial = status(); initial.options.interface_language = 'en';
env.respond(env.posted[0], initial); await flush();
env.elements.get('language').value = 'ja';
env.elements.get('options-form').fire('change');
env.elements.get('interface_language').value = 'ja';
env.elements.get('interface_language').fire('change');
const hiddenRequest = env.posted.at(-1);
await env.visibility(true);
const hiddenState = ['interface_language', 'language', 'server-state', 'message'].map(id => {
  const element = env.elements.get(id); return [element.value, element.textContent, element.hidden];
});
env.respond(hiddenRequest, {interface_language: 'ko'}); await flush();
assert.deepEqual(['interface_language', 'language', 'server-state', 'message'].map(id => {
  const element = env.elements.get(id); return [element.value, element.textContent, element.hidden];
}), hiddenState);
assert.equal(env.tasks.size, 0);
await env.visibility(false);
env.respond(env.posted.at(-1), initial); await flush();
assert.equal(env.elements.get('interface_language').value, 'ja');
assert.equal(env.elements.get('language').value, 'ja');
env.elements.get('interface_language').value = 'ko';
env.elements.get('interface_language').fire('change');
const disposedRequest = env.posted.at(-1);
const lateReply = env.scope.idolyServerReply;
app.dispose();
const count = env.posted.length;
const before = env.elements.get('server-state').textContent;
lateReply(disposedRequest.id, {id: disposedRequest.id, ok: true, result: {interface_language: 'en'}});
await flush(); await env.tick(60000);
assert.equal(env.elements.get('interface_language').value, 'ko');
assert.equal(env.elements.get('server-state').textContent, before);
assert.equal(env.elements.get('language').value, 'ja');
assert.equal(env.posted.length, count);
assert.equal(env.tasks.size, 0);
""")


def test_structured_startup_error_keeps_its_message_visible() -> None:
    run_js(r"""
const env = environment(); const app = api.createSettingsApp(env.scope, env.document, env.timers);
env.respond(env.posted[0], {state: 'failed', running: false, options: status().options,
  runtime: null, last_error: {code: 'startup_failed', message: 'Local startup failed', type: 'ValueError'}});
await flush();
assert.equal(env.elements.get('server-summary').textContent, 'Local startup failed');
app.dispose();
""")


def test_graphics_choices_match_native_supported_presets_and_numeric_quality_labels() -> None:
    import re
    html = (WEB / "index.html").read_text()
    def choices(identifier):
        body = re.search(r'<select id="' + identifier + r'"[^>]*>(.*?)</select>', html).group(1)
        return re.findall(r'<option value="([^"]+)">([^<]+)</option>', body)
    assert [value for value, _ in choices('render_scale_preset')] == ['0.25', '0.5', '0.75', '1', '1.25', '1.5', '2', 'custom']
    assert [value for value, _ in choices('max_buffer_pixel_preset')] == ['720', '1080', '1440', '1920', '2560', '3840', '4096', 'custom']
    for value, label in choices('quality'):
        assert '(' + value + ')' in label
    assert 'min="0.25" max="2"' in html and 'min="256" max="4096"' in html
    assert [value for value, _ in choices('interface_language')] == ['system', 'ko', 'ja', 'en']


def test_partial_native_startup_status_keeps_interface_choice_and_forms_disabled() -> None:
    run_js(r"""
const env = environment(); env.scope.navigator = {language: 'en-US'};
const app = api.createSettingsApp(env.scope, env.document, env.timers);
env.elements.get('interface_language').value = 'ja';
env.elements.get('interface_language').fire('change');
const interfaceRequest = env.posted.at(-1);
assert.deepEqual(interfaceRequest, {id: interfaceRequest.id, action: 'save_interface_language', interface_language: 'ja'});
env.respond(interfaceRequest, {interface_language: 'ja'}); await flush();
env.respond(env.posted[0], {state: 'starting', running: false, options: {}, runtime: {}, last_error: null});
await flush();
assert.equal(env.elements.get('interface_language').value, 'ja');
assert.equal(env.elements.get('interface_language').disabled, false);
for (const name of ['options', 'presentation', 'playback', 'media']) assert.equal(env.elements.get(name+'-fields').disabled, true);
assert.equal(env.elements.get('server-state').textContent, api.translateUI('준비 중', 'ja'));
env.scope.idolyServerEvent({event: 'error', status: {state: 'failed', running: false, options: {}, runtime: {},
  last_error: {code:'not_ready', message:'The native startup error remains readable'}}});
assert.equal(env.elements.get('server-summary').textContent, 'The native startup error remains readable');
assert.equal(env.elements.get('interface_language').value, 'ja');
assert.equal(env.elements.get('resources-download').disabled, true);
app.dispose();
""")


def test_diagnostics_copy_sends_exact_visible_text_before_server_ready() -> None:
    run_js(r"""
const env = environment();
env.scope.navigator = {language:'en-US'};
Object.defineProperty(env.scope.navigator, 'clipboard', {get() { throw new Error('Browser clipboard must not be used'); }});
const visible = 'Native startup\n한글・日本語 😀\n<img src=x onerror=malicious>';
env.elements.get('diagnostics').textContent = visible;
const app = api.createSettingsApp(env.scope, env.document, env.timers);
assert.equal(env.elements.get('diagnostics-copy').disabled, false);
assert.equal(env.elements.get('options-fields').disabled, true);
env.elements.get('diagnostics-copy').fire('click');
const copy = env.posted.at(-1);
assert.deepEqual(copy, {id:copy.id, action:'diagnostics_copy', text:visible});
assert.equal(env.elements.get('diagnostics-copy').disabled, true);
env.elements.get('diagnostics-copy').fire('click');
assert.equal(env.posted.length, 2, 'Status and one explicit copy only');
env.respond(copy, {copied:true}); await flush();
assert.equal(env.elements.get('diagnostics-copy-feedback').textContent, 'Diagnostics copied.');
assert.equal(env.elements.get('diagnostics-copy-feedback').hidden, false);
assert.equal(env.elements.get('diagnostics-copy-feedback').dataset.error, 'false');
assert.equal(env.elements.get('diagnostics-copy').disabled, false);
assert.equal(env.elements.get('options-fields').disabled, true);
app.dispose();
""")


@pytest.mark.parametrize('language', ['ko', 'ja', 'en'])
def test_diagnostics_copy_failure_feedback_is_localized_and_retryable(language) -> None:
    run_js("const language = " + json.dumps(language) + r""";
const env = environment(); env.scope.navigator = {language};
const app = api.createSettingsApp(env.scope, env.document, env.timers);
env.respond(env.posted[0], {state:'failed', running:false, options:{}, runtime:{}, last_error:{message:'Startup failed'}});
await flush();
const text = env.elements.get('diagnostics').textContent;
assert.ok(text.length > 0);
assert.equal(env.elements.get('diagnostics-copy').disabled, false);
env.elements.get('diagnostics-copy').fire('click');
let copy = env.posted.at(-1);
env.scope.idolyServerReply(copy.id, {id:copy.id, ok:false, error:{message:'native failure stays out of the localized copy feedback'}});
await flush();
assert.equal(env.elements.get('diagnostics-copy-feedback').textContent,
  api.translateUI('진단을 복사하지 못했습니다. 다시 시도해 주세요.', language));
assert.equal(env.elements.get('diagnostics-copy-feedback').dataset.error, 'true');
assert.equal(env.elements.get('diagnostics-copy').disabled, false);
env.elements.get('diagnostics-copy').fire('click');
copy = env.posted.at(-1); env.respond(copy, {copied:true}); await flush();
assert.equal(env.elements.get('diagnostics-copy-feedback').textContent, api.translateUI('진단을 복사했습니다.', language));
assert.equal(env.elements.get('diagnostics-copy-feedback').dataset.error, 'false');
assert.equal(env.elements.get('diagnostics').textContent, text);
app.dispose();
""")


def test_diagnostics_copy_contract_uses_utf8_byte_limit_and_no_extra_keys() -> None:
    run_js(r"""
const env = environment(); const bridge = api.createBridge(env.scope, env.timers);
for (const payload of [{text:'가'.repeat(10923)}, {text:'😀'.repeat(8193)}, {text:'\ud800'},
  {text:'ok',path:'/private'}, {text:12}, {text:'\0'.repeat(32768)}]) await assert.rejects(bridge.request('diagnostics_copy',payload));
assert.equal(env.posted.length, 0);
for (const text of ['가'.repeat(10922)+'ab', '😀'.repeat(8192)]) {
  assert.equal(Buffer.byteLength(text,'utf8'), 32768);
  const pending = bridge.request('diagnostics_copy',{text});
  const copy = env.posted.at(-1); assert.equal(copy.text,text);
  env.respond(copy,{copied:true}); await pending;
}
bridge.dispose();
""")


def test_diagnostics_keeps_http_readiness_transfers_and_bounds_every_visible_copy_byte() -> None:
    run_js(r"""
const env = environment(); const app = api.createSettingsApp(env.scope, env.document, env.timers);
const ready = status();
ready.native = {schema:1, http_readiness:{schema:1,ok:false,transport:'NSURLSession',http_status:0,error_code:'waiting',body_is_json:false,received_bytes:0,worker_main_thread:false},
  resource_import_progress:{event:'resource_import_progress',request_id:2,stage:'copying',copied_bytes:50,total_bytes:100}};
ready.runtime.http_requests = {total_requests:8,active_requests:1,completed_requests:6,failed_requests:1,
  last_request:{request_id:8,method:'GET',path:'/client/playback',http_status:200,phase:'completed',elapsed_ms:3},recent_requests:[]};
ready.runtime.resource_transfer = {requests:4};
ready.runtime.asset_transfer = {requests:5};
ready.runtime.logs = Array.from({length:40}, (_,index)=>'行'+index+'😀한글'.repeat(230));
env.respond(env.posted[0],ready);await flush();
const text = env.elements.get('diagnostics').textContent;
assert.ok(Buffer.byteLength(text,'utf8') <= 32768);
assert.equal(Buffer.from(text,'utf8').toString('utf8'),text,'No broken surrogate pair at the display limit');
assert.ok(text.includes('http_readiness') && text.includes('NSURLSession'));
assert.ok(text.includes('resource_import_progress') && text.includes('copied_bytes'));
assert.ok(text.includes('http_requests') && text.includes('/client/playback'));
assert.ok(text.includes('resource_transfer') && text.includes('asset_transfer'));
assert.ok(text.includes('… 표시 한도로 나머지 진단은 생략했습니다.'));
env.elements.get('diagnostics-copy').fire('click');
const copy = env.posted.at(-1);
assert.equal(copy.action,'diagnostics_copy');assert.equal(copy.text,text);
assert.ok(Buffer.byteLength(JSON.stringify(copy),'utf8') < 65536);
env.respond(copy,{copied:true});await flush();
app.dispose();
""")


def test_diagnostic_display_is_copyable_even_with_many_escaped_control_characters() -> None:
    run_js(r"""
const env=environment();const app=api.createSettingsApp(env.scope,env.document,env.timers);
const ready=status();ready.runtime.logs=Array.from({length:40},()=>String.fromCharCode(0).repeat(1000));
env.respond(env.posted[0],ready);await flush();
const text=env.elements.get('diagnostics').textContent;
assert.ok(Buffer.byteLength(text,'utf8')<=32768);
env.elements.get('diagnostics-copy').fire('click');
const copy=env.posted.at(-1);
assert.equal(copy.action,'diagnostics_copy');assert.equal(copy.text,text);
assert.ok(Buffer.byteLength(JSON.stringify(copy),'utf8')<65536);
env.respond(copy,{copied:true});await flush();app.dispose();
""")


def test_empty_diagnostics_copy_is_disabled_without_changing_other_controls() -> None:
    run_js(r"""
const env=environment();const app=api.createSettingsApp(env.scope,env.document,env.timers);
assert.equal(env.elements.get('diagnostics').textContent,'');
assert.equal(env.elements.get('diagnostics-copy').disabled,true);
env.elements.get('diagnostics-copy').fire('click');assert.equal(env.posted.length,1);
app.dispose();
""")


def test_diagnostic_copy_preserves_consumed_unity_language_and_scoped_octo_budget() -> None:
    run_js(r"""
const env = environment(); const app = api.createSettingsApp(env.scope, env.document, env.timers);
const ready = status();
ready.native = {
  unity_host: {consumed_bundle_language: 'ja', first_warmup_verified: true},
  late_startup_calls: 2,
  octo_budget: {applied: true, scoped_local_only: true, timeout_seconds: 330},
  unrelated_private_field: 'must-not-be-copied'
};
env.respond(env.posted[0], ready); await flush();
const visible = JSON.parse(env.elements.get('diagnostics').textContent);
assert.deepEqual(visible.native.unity_host, ready.native.unity_host);
assert.equal(visible.native.late_startup_calls, 2);
assert.deepEqual(visible.native.octo_budget, ready.native.octo_budget);
assert.equal(visible.native.unrelated_private_field, undefined);
env.elements.get('diagnostics-copy').fire('click');
const copy = env.posted.at(-1); assert.equal(copy.action, 'diagnostics_copy');
const copied = JSON.parse(copy.text);
assert.equal(copied.native.unity_host.consumed_bundle_language, 'ja');
assert.equal(copied.native.unity_host.first_warmup_verified, true);
assert.deepEqual(copied.native.octo_budget, ready.native.octo_budget);
assert.equal(copy.text.includes('must-not-be-copied'), false);
env.respond(copy, {copied: true}); await flush(); app.dispose();
""")


def test_import_progress_advances_only_its_matching_request_inactivity_deadline() -> None:
    run_js(r"""
const env = environment(); const bridge = api.createBridge(env.scope, env.timers);
const seen = []; bridge.subscribe(value => seen.push(value));
const request = bridge.request('resources_import').catch(error => error.message);
const id = env.posted.at(-1).id;
await env.tick(100000);
const progress = {event:'resource_import_progress',request_id:id,stage:'copying',copied_bytes:25,total_bytes:100};
env.scope.idolyServerEvent(progress);
await env.tick(100000);
assert.equal(seen.length,1,'A live copy can pass the old two-minute total deadline');
for (const invalid of [
  {...progress,request_id:id+1,copied_bytes:50},
  {...progress,copied_bytes:NaN},
  {...progress,copied_bytes:101},
  {...progress,stage:'preparing',copied_bytes:0},
  {...progress,copied_bytes:24}
]) env.scope.idolyServerEvent(invalid);
assert.equal(seen.length,1,'Wrong IDs, invalid counts and regressions are ignored');
env.scope.idolyServerEvent(progress);
await env.tick(20001);
assert.match(await request,/지연/,'An unchanged heartbeat cannot defer inactivity forever');
env.scope.idolyServerEvent({...progress,copied_bytes:75});
assert.equal(seen.length,2,'An expired request cannot emit progress');
bridge.dispose(); assert.equal(env.tasks.size,0);
""")


def test_import_copy_progress_overrides_old_jobs_then_hands_off_to_current_validation() -> None:
    run_js(r"""
const env = environment(); const app = api.createSettingsApp(env.scope,env.document,env.timers);
const old = status();
old.resource_operation={accepted:false,ready:false,error:{code:'previous_archive_failed'}};
old.runtime.resource_library.job={job_id:'previous-import',action:'import',state:'completed',total_files:9,verified_files:9};
env.respond(env.posted[0],old); await flush();
env.elements.get('resources-import').fire('click');
const request=env.posted.at(-1);
assert.match(env.elements.get('resource-state').textContent,/선택 대기/);
assert.equal(env.elements.get('resource-progress').hidden,true,'Do not invent a percentage before selection');
const progress=(stage,copied,total)=>env.scope.idolyServerEvent({event:'resource_import_progress',request_id:request.id,stage,copied_bytes:copied,total_bytes:total});
progress('preparing',0,0);
assert.match(env.elements.get('resource-summary').textContent,/제공자/);
assert.equal(env.elements.get('resource-progress').value,undefined,'Unknown total is indeterminate');
progress('copying',25,100);
assert.equal(env.elements.get('resource-progress').value,25);
assert.equal(env.elements.get('resource-progress').max,100);
assert.match(env.elements.get('resource-detail').textContent,/25 B \/ 100 B · 25%/);
env.scope.idolyServerEvent({event:'status',status:old});
assert.match(env.elements.get('resource-state').textContent,/복사 중/,'An earlier completed job cannot conceal the native copy');
progress('queued',100,100);
env.respond(request,{accepted:true,ready:false,job:null}); await flush();
assert.match(env.elements.get('resource-summary').textContent,/목록과 내용을 검증/);
assert.equal(env.elements.get('resource-progress').value,undefined);
assert.equal(env.elements.get('resources-import').disabled,true);
const preparing=status(); preparing.resource_operation={accepted:true,ready:false,job:null};
env.respond(env.posted.at(-1),preparing); await flush();
const running=status(); running.resource_operation={accepted:true,ready:false,job:null};
running.runtime.resource_library.job={job_id:'new-import',action:'import',state:'running',total_files:4,verified_files:2,total_bytes:800,verified_bytes:400,imported_files:2,phase_active_files:{checking:1}};
env.scope.idolyServerEvent({event:'status',status:running});
assert.equal(env.elements.get('resource-progress').value,2);
assert.equal(env.elements.get('resource-progress').max,4);
assert.match(env.elements.get('resource-summary').textContent,/2\/4/);
assert.equal(env.elements.get('resources-cancel').disabled,false);
const completed={...running.runtime.resource_library.job,state:'completed',verified_files:4,verified_bytes:800,imported_files:4};
env.scope.idolyServerEvent({event:'resource_result',accepted:true,ready:true,output_path:null,job:completed});
assert.equal(env.elements.get('resource-state').textContent,'완료');
assert.match(env.elements.get('message').textContent,/가져오기를 마쳤/);
assert.equal(env.elements.get('resource-progress').value,4);
app.dispose();
""")


def test_import_cancel_and_copy_failure_clear_busy_controls_and_reject_stale_progress() -> None:
    run_js(r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
env.respond(env.posted[0],status()); await flush();
env.elements.get('resources-import').fire('click');
const cancelled=env.posted.at(-1);
env.scope.idolyServerReply(cancelled.id,{id:cancelled.id,ok:false,error:{message:'파일 선택을 취소했습니다.'}});
await flush(); env.respond(env.posted.at(-1),status()); await flush();
assert.equal(env.elements.get('resources-import').disabled,false);
assert.equal(env.elements.get('resource-progress').hidden,true);
env.elements.get('resources-import').fire('click'); const failed=env.posted.at(-1);
env.scope.idolyServerEvent({event:'resource_import_progress',request_id:cancelled.id,stage:'copying',copied_bytes:25,total_bytes:100});
assert.match(env.elements.get('resource-state').textContent,/선택 대기/);
env.scope.idolyServerEvent({event:'resource_import_progress',request_id:failed.id,stage:'copying',copied_bytes:25,total_bytes:100});
env.scope.idolyServerEvent({event:'resource_import_progress',request_id:failed.id,stage:'failed',copied_bytes:25,total_bytes:100});
env.scope.idolyServerReply(failed.id,{id:failed.id,ok:false,error:{message:'ZIP 파일을 앱 보관 폴더로 가져오지 못했습니다.'}});
await flush(); env.respond(env.posted.at(-1),status()); await flush();
assert.equal(env.elements.get('resource-state').textContent,'실패');
assert.match(env.elements.get('resource-summary').textContent,/마치지 못/);
assert.equal(env.elements.get('message').dataset.error,'true');
assert.equal(env.elements.get('resources-import').disabled,false);
app.dispose();
""")


@pytest.mark.parametrize("language,copy_label,preparing_label", [
    ("ko","ZIP 복사 중","ZIP 검증 준비"),
    ("ja","ZIPをコピー中","ZIP検証を準備中"),
    ("en","Copying ZIP","Preparing ZIP validation"),
])
def test_import_stage_labels_follow_server_interface_language(language,copy_label,preparing_label) -> None:
    run_js("const LANGUAGE="+json.dumps(language)+"; const COPY="+json.dumps(copy_label)+"; const PREPARING="+json.dumps(preparing_label)+";\n"+r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
const ready=status(); ready.options.interface_language=LANGUAGE;
env.respond(env.posted[0],ready); await flush();
env.elements.get('resources-import').fire('click'); const id=env.posted.at(-1).id;
env.scope.idolyServerEvent({event:'resource_import_progress',request_id:id,stage:'copying',copied_bytes:50,total_bytes:100});
assert.equal(env.elements.get('resource-state').textContent,COPY);
env.scope.idolyServerEvent({event:'resource_import_progress',request_id:id,stage:'queued',copied_bytes:100,total_bytes:100});
assert.equal(env.elements.get('resource-state').textContent,PREPARING);
app.dispose();
""")


def test_import_progress_recovers_after_background_and_does_not_adopt_an_older_zip() -> None:
    run_js(r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
const old=status();
old.native={resource_import_progress:{event:'resource_import_progress',request_id:1,stage:'queued',copied_bytes:100,total_bytes:100}};
env.respond(env.posted[0],old); await flush();
env.elements.get('resources-import').fire('click'); const id=env.posted.at(-1).id;
assert.ok(id>1);
env.scope.idolyServerEvent({event:'status',status:old});
assert.match(env.elements.get('resource-state').textContent,/선택 대기/);
await env.visibility(true);
await env.visibility(false);
const selecting=status();
selecting.native={resource_import_progress:{event:'resource_import_progress',request_id:id,stage:'selecting',copied_bytes:0,total_bytes:0}};
env.respond(env.posted.at(-1),selecting); await flush();
assert.match(env.elements.get('resource-state').textContent,/선택 대기/);
assert.equal(env.elements.get('resources-import').disabled,true,'The native picker still owns the operation');
const copying=status();
copying.native={resource_import_progress:{event:'resource_import_progress',request_id:id,stage:'copying',copied_bytes:60,total_bytes:100}};
env.scope.idolyServerEvent({event:'status',status:copying});
assert.match(env.elements.get('resource-detail').textContent,/60%/);
const cancelled=status(); cancelled.native={resource_import_progress:null};
env.scope.idolyServerEvent({event:'status',status:cancelled});
assert.equal(env.elements.get('resources-import').disabled,false,'Native cancellation after background clears the busy display');
assert.equal(env.elements.get('resource-progress').hidden,true);
app.dispose();
""")


def test_import_late_backend_failure_displays_failed_and_reenables_import() -> None:
    run_js(r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
env.respond(env.posted[0],status()); await flush();
env.elements.get('resources-import').fire('click'); const request=env.posted.at(-1);
env.scope.idolyServerEvent({event:'resource_import_progress',request_id:request.id,stage:'queued',copied_bytes:100,total_bytes:100});
env.respond(request,{accepted:true,ready:false,job:null}); await flush();
const working=status(); working.resource_operation={accepted:true,ready:false,job:null};
env.respond(env.posted.at(-1),working); await flush();
assert.equal(env.elements.get('resources-import').disabled,true);
env.scope.idolyServerEvent({event:'resource_result',accepted:false,ready:false,error:{code:'archive_failed'}});
const failed=status(); failed.native={resource_import_progress:null};
failed.resource_operation={accepted:false,ready:false,error:{code:'archive_failed'}};
env.respond(env.posted.at(-1),failed); await flush();
assert.equal(env.elements.get('resource-state').textContent,'실패');
assert.equal(env.elements.get('message').dataset.error,'true');
assert.equal(env.elements.get('resources-import').disabled,false);
app.dispose();
""")


def test_timed_out_copy_still_recovers_observed_native_progress_instead_of_claiming_failure() -> None:
    run_js(r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
env.respond(env.posted[0],status()); await flush();
env.elements.get('resources-import').fire('click'); const id=env.posted.at(-1).id;
env.scope.idolyServerEvent({event:'resource_import_progress',request_id:id,stage:'copying',copied_bytes:25,total_bytes:100});
await env.tick(120001);
assert.match(env.elements.get('message').textContent,/지연/);
assert.match(env.elements.get('resource-state').textContent,/복사 중/,'A lost reply is not evidence the native copy failed');
const recovered=status();
recovered.native={resource_import_progress:{event:'resource_import_progress',request_id:id,stage:'copying',copied_bytes:75,total_bytes:100}};
env.respond(env.posted.at(-1),recovered); await flush();
assert.match(env.elements.get('resource-detail').textContent,/75%/);
assert.equal(env.elements.get('message').hidden,true,'Observed resumed work clears the old delay notice');
assert.equal(env.elements.get('resources-import').disabled,true);
app.dispose();
""")


@pytest.mark.parametrize("accepted,ready,label", [
    (False,False,"실패"),
    (True,True,"완료"),
])
def test_import_recovers_terminal_archive_state_after_missing_initial_reply_while_hidden(accepted,ready,label) -> None:
    run_js("const ACCEPTED="+json.dumps(accepted)+"; const READY="+json.dumps(ready)+"; const LABEL="+json.dumps(label)+";\n"+r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
env.respond(env.posted[0],status()); await flush();
env.elements.get('resources-import').fire('click'); const id=env.posted.at(-1).id;
env.scope.idolyServerEvent({event:'resource_import_progress',request_id:id,stage:'queued',copied_bytes:100,total_bytes:100});
await env.visibility(true);
// The command reply and backend result event were lost while the page was hidden.
env.scope.idolyServerReply(id,{id,ok:true,result:{accepted:true,ready:false,job:null}});
env.scope.idolyServerEvent({event:'resource_result',accepted:ACCEPTED,ready:READY,output_path:null});
await env.visibility(false);
const terminal=status(); terminal.native={resource_import_progress:null};
terminal.resource_operation={accepted:ACCEPTED,ready:READY,job:null};
env.respond(env.posted.at(-1),terminal); await flush();
assert.equal(env.elements.get('resource-state').textContent,LABEL);
assert.equal(env.elements.get('resources-import').disabled,false,'A missed initial reply must not leave an eternal queued state');
assert.match(env.elements.get('resource-summary').textContent,ACCEPTED ? /마쳤/ : /마치지 못/);
app.dispose();
""")


def test_each_real_setting_change_autosaves_without_a_save_button() -> None:
    run_js(r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
let current=status(); env.respond(env.posted[0],current); await flush();
for(const [name,key,value,action] of [
  ['options','language','en','save_options'],
  ['presentation','quality','40','save_presentation'],
  ['playback','wait_for_orientation',false,'save_playback'],
  ['playback','mute_audience',true,'save_playback'],
  ['playback','live_view','130','save_playback'],
  ['media','hide_video_mv',true,'save_media']
]) {
  const input=env.elements.get(key); if(input.type==='checkbox') input.checked=value; else input.value=value;
  input.fire('change'); const request=env.posted.at(-1);
  assert.equal(request.action,action); assert.equal(env.elements.get(name+'-save-feedback').dataset.state,'saving');
  assert.equal(env.elements.get(name+'-fields').disabled,false);
  assert.equal(env.elements.get(name+'-save-retry').hidden,true);
  current=savedStatus(request,current); env.respond(request,current); await flush();
  assert.equal(env.elements.get(name+'-save-feedback').dataset.state,'saved');
}
app.dispose(); assert.equal(env.tasks.size,0);
""")


def test_autosave_keeps_newer_edits_and_sends_only_one_followup_after_an_inflight_save() -> None:
    run_js(r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
env.respond(env.posted[0],status()); await flush();
env.elements.get('quality').value='40'; env.elements.get('quality').fire('change'); const first=env.posted.at(-1);
env.elements.get('quality').value='100'; env.elements.get('quality').fire('change');
assert.equal(env.elements.get('quality').value,'100');
assert.equal(env.posted.filter(item=>item.action==='save_presentation').length,1);
const firstSaved=savedStatus(first); env.respond(first,firstSaved); await flush();
assert.equal(env.elements.get('quality').value,'100','A slow reply cannot restore the earlier selection');
const latest=env.posted.at(-1); assert.equal(latest.settings.quality,100);
assert.equal(env.posted.filter(item=>item.action==='save_presentation').length,2);
env.respond(latest,savedStatus(latest,firstSaved)); await flush();
assert.equal(env.elements.get('presentation-save-feedback').dataset.state,'saved');
app.dispose();
""")


def test_invalid_number_is_never_autosaved_and_valid_input_debounces_then_flushes_on_blur() -> None:
    run_js(r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
env.respond(env.posted[0],status()); await flush();
env.elements.get('render_scale').value=''; env.elements.get('render_scale').fire('input');
await env.tick(600);
assert.equal(env.posted.filter(item=>item.action==='save_presentation').length,0);
assert.equal(env.elements.get('presentation-save-feedback').dataset.state,'invalid');
env.elements.get('render_scale').value='1.75'; env.elements.get('render_scale').fire('input');
await env.tick(599); assert.equal(env.posted.filter(item=>item.action==='save_presentation').length,0);
env.elements.get('render_scale').fire('blur'); const request=env.posted.at(-1);
assert.equal(request.settings.render_scale,1.75);
env.respond(request,savedStatus(request)); await flush(); await env.tick(1);
assert.equal(env.posted.filter(item=>item.action==='save_presentation').length,1);
app.dispose();
""")


def test_failed_autosave_preserves_values_and_retries_only_on_user_action() -> None:
    run_js(r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
env.respond(env.posted[0],status()); await flush();
env.elements.get('wait_for_orientation').checked=false; env.elements.get('wait_for_orientation').fire('change');
const request=env.posted.at(-1);
env.scope.idolyServerReply(request.id,{id:request.id,ok:false,error:{message:'failed'}});
await flush();
assert.equal(env.elements.get('playback-save-feedback').dataset.state,'failed');
assert.equal(env.elements.get('playback-save-retry').hidden,false);
assert.equal(env.elements.get('wait_for_orientation').checked,false);
await env.tick(4000); env.respond(env.posted.at(-1),status()); await flush();
assert.equal(env.posted.filter(item=>item.action==='save_playback').length,1,'Polling must not create a save retry loop');
assert.equal(env.elements.get('wait_for_orientation').checked,false);
env.elements.get('playback-save-retry').fire('click'); const retry=env.posted.at(-1);
assert.equal(retry.action,'save_playback'); assert.equal(retry.settings.wait_for_orientation,false);
env.respond(retry,savedStatus(retry)); await flush();
assert.equal(env.elements.get('playback-save-retry').hidden,true);
app.dispose();
""")


def test_old_save_reply_cannot_repaint_a_different_form_that_already_saved() -> None:
    run_js(r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
env.respond(env.posted[0],status()); await flush();
env.elements.get('quality').value='40'; env.elements.get('quality').fire('change'); const graphics=env.posted.at(-1);
env.elements.get('wait_for_orientation').checked=false; env.elements.get('wait_for_orientation').fire('change'); const playback=env.posted.at(-1);
const oldGraphics=savedStatus(graphics);
env.respond(playback,savedStatus(playback,oldGraphics)); await flush();
assert.equal(env.elements.get('wait_for_orientation').checked,false);
env.respond(graphics,oldGraphics); await flush();
assert.equal(env.elements.get('wait_for_orientation').checked,false);
assert.equal(env.elements.get('quality').value,'40');
app.dispose();
""")


def test_debounced_edit_survives_background_without_sending_hidden_requests() -> None:
    run_js(r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
env.respond(env.posted[0],status()); await flush();
env.elements.get('render_scale').value='1.875'; env.elements.get('render_scale').fire('input');
await env.visibility(true); assert.equal(env.tasks.size,0);
await env.tick(60000); assert.equal(env.posted.filter(item=>item.action==='save_presentation').length,0);
await env.visibility(false); env.respond(env.posted.at(-1),status()); await flush();
const request=env.posted.at(-1); assert.equal(request.action,'save_presentation'); assert.equal(request.settings.render_scale,1.875);
env.respond(request,savedStatus(request)); await flush(); app.dispose(); assert.equal(env.tasks.size,0);
""")


def test_launch_barrier_waits_for_latest_autosave_and_keeps_inputs_locked_until_native_release() -> None:
    run_js(r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
env.respond(env.posted[0],status()); await flush();
env.elements.get('quality').value='40'; env.elements.get('quality').fire('change'); const first=env.posted.at(-1);
env.elements.get('quality').value='100'; env.elements.get('quality').fire('change');
env.elements.get('render_scale').value='1.875'; env.elements.get('render_scale').fire('input');
const nonce='11111111-2222-3333-4444-555555555555';
assert.equal(env.scope.idolyServerFlushSettings(nonce),undefined); await flush();
assert.equal(env.document.documentElement.dataset.settingsFlush,'saving');
assert.equal(env.elements.get('presentation-fields').disabled,true);
assert.equal(env.posted.filter(item=>item.action==='launch_settings_barrier').length,0);
const firstSaved=savedStatus(first); env.respond(first,firstSaved); await flush();
const latest=env.posted.at(-1); assert.equal(latest.action,'save_presentation');
assert.equal(latest.settings.quality,100); assert.equal(latest.settings.render_scale,1.875);
assert.equal(env.posted.filter(item=>item.action==='launch_settings_barrier').length,0);
env.respond(latest,savedStatus(latest,firstSaved)); await flush();
const ack=env.posted.at(-1); assert.deepEqual(ack,{id:ack.id,action:'launch_settings_barrier',nonce,ready:true});
assert.equal(env.document.documentElement.dataset.settingsFlush,'ready');
env.respond(ack,{launched:true}); await flush();
assert.equal(env.elements.get('presentation-fields').disabled,true);
env.scope.idolyServerReleaseSettingsFlush('00000000-0000-0000-0000-000000000000');
assert.equal(env.elements.get('presentation-fields').disabled,true,'An unrelated nonce cannot unlock launch settings');
env.scope.idolyServerReleaseSettingsFlush(nonce);
assert.equal(env.elements.get('presentation-fields').disabled,false);
assert.equal(env.document.documentElement.dataset.settingsFlush,'failed');
app.dispose(); assert.equal(env.scope.idolyServerFlushSettings,undefined);
""")


def test_invalid_settings_and_failed_flush_never_acknowledge_ready_to_launch() -> None:
    run_js(r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
env.respond(env.posted[0],status()); await flush();
env.elements.get('render_scale').value=''; env.elements.get('render_scale').fire('input');
const nonce='11111111-2222-3333-4444-555555555555';
env.scope.idolyServerFlushSettings(nonce); await flush();
const ack=env.posted.at(-1); assert.equal(ack.action,'launch_settings_barrier'); assert.equal(ack.ready,false);
assert.equal(env.posted.filter(item=>item.action==='save_presentation').length,0);
env.respond(ack,{launched:false}); await flush();
assert.equal(env.elements.get('presentation-fields').disabled,false);
assert.equal(env.elements.get('presentation-save-feedback').dataset.state,'invalid');
app.dispose();
""")


def test_bridge_accepts_only_bounded_uuid_launch_barrier_payloads() -> None:
    run_js(r"""
const env=environment(); const bridge=api.createBridge(env.scope,env.timers);
for(const payload of [{nonce:'bad',ready:true},{nonce:'11111111-2222-3333-4444-555555555555',ready:'true'},
 {nonce:'11111111-2222-3333-4444-555555555555',ready:true,path:'/private'}]) await assert.rejects(bridge.request('launch_settings_barrier',payload));
assert.equal(env.posted.length,0);
const request=bridge.request('launch_settings_barrier',{nonce:'AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE',ready:false});
env.respond(env.posted.at(-1),{launched:false}); await request; bridge.dispose();
""")


def test_launch_barrier_refuses_ready_when_the_latest_queued_save_fails() -> None:
    run_js(r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
env.respond(env.posted[0],status()); await flush();
env.elements.get('quality').value='40'; env.elements.get('quality').fire('change'); const first=env.posted.at(-1);
env.elements.get('quality').value='100'; env.elements.get('quality').fire('change');
env.scope.idolyServerFlushSettings('11111111-2222-3333-4444-555555555555'); await flush();
env.respond(first,savedStatus(first)); await flush();
const latest=env.posted.at(-1); assert.equal(latest.settings.quality,100);
env.scope.idolyServerReply(latest.id,{id:latest.id,ok:false,error:{message:'disk unavailable'}});
await flush();
const ack=env.posted.at(-1); assert.equal(ack.action,'launch_settings_barrier'); assert.equal(ack.ready,false);
assert.equal(env.elements.get('quality').value,'100');
assert.equal(env.elements.get('presentation-save-feedback').dataset.state,'failed');
env.respond(ack,{launched:false}); await flush();
assert.equal(env.elements.get('presentation-fields').disabled,false);
assert.equal(env.elements.get('presentation-save-retry').hidden,false);
app.dispose();
""")


@pytest.mark.parametrize("retry_succeeds", [True,False])
def test_launch_barrier_retries_failed_interface_save_once_without_changing_game_language(retry_succeeds) -> None:
    run_js("const SUCCEEDS="+json.dumps(retry_succeeds)+";\n"+r"""
const env=environment(); const app=api.createSettingsApp(env.scope,env.document,env.timers);
const initial=status(); initial.options.interface_language='ko';
env.respond(env.posted[0],initial); await flush();
env.elements.get('language').value='ja'; env.elements.get('language').fire('change');
const options=env.posted.at(-1); assert.equal(options.action,'save_options');
env.elements.get('interface_language').value='en'; env.elements.get('interface_language').fire('change');
const firstInterface=env.posted.at(-1);
env.scope.idolyServerReply(firstInterface.id,{id:firstInterface.id,ok:false,error:{message:'temporary failure'}});
await flush();
env.scope.idolyServerFlushSettings('11111111-2222-3333-4444-555555555555'); await flush();
assert.equal(env.posted.filter(item=>item.action==='launch_settings_barrier').length,0,'Game options must finish first');
env.respond(options,savedStatus(options,initial)); await flush(); await flush();
const retry=env.posted.at(-1); assert.equal(retry.action,'save_interface_language'); assert.equal(retry.interface_language,'en');
assert.equal(env.elements.get('language').value,'ja');
if(SUCCEEDS) env.respond(retry,{interface_language:'en'});
else env.scope.idolyServerReply(retry.id,{id:retry.id,ok:false,error:{message:'still unavailable'}});
await flush(); await flush();
const ack=env.posted.at(-1); assert.equal(ack.action,'launch_settings_barrier'); assert.equal(ack.ready,SUCCEEDS);
assert.equal(env.posted.filter(item=>item.action==='save_interface_language').length,2,'Only one retry per explicit launch attempt');
assert.equal(env.posted.filter(item=>item.action==='save_options').length,1);
assert.equal(env.elements.get('language').value,'ja');
env.respond(ack,{launched:SUCCEEDS}); await flush();
app.dispose(); assert.equal(env.tasks.size,0);
""")


def test_categories_defaults_and_local_fold_preferences_do_not_save_server_settings():
    run_js(r"""
const env=environment(),store=new Map();env.scope.localStorage={getItem:key=>store.get(key)||null,setItem:(key,value)=>store.set(key,value)};
const app=api.createSettingsApp(env.scope,env.document,env.timers);
assert.equal(env.elements.get('category-panel-console').hidden,false);
for(const name of ['server','users','content','graphics'])assert.equal(env.elements.get('category-panel-'+name).hidden,true);
for(const name of ['diagnostics','accounts','official','events','resources'])assert.equal(env.elements.get('panel-'+name).open,false);
assert.equal(env.elements.get('panel-graphics').open,true);
env.elements.get('category-graphics').fire('click');assert.equal(env.elements.get('category-panel-graphics').hidden,false);
assert.equal(env.elements.get('category-panel-console').hidden,true);
assert.equal(env.elements.get('category-graphics').getAttribute('aria-selected'),'true');
env.elements.get('panel-graphics').open=false;env.elements.get('panel-graphics').fire('toggle');
assert.equal(env.posted.length,1,'Navigation/folding is not a server mutation');app.dispose();
const reopened=environment();reopened.scope.localStorage=env.scope.localStorage;
const again=api.createSettingsApp(reopened.scope,reopened.document,reopened.timers);
assert.equal(reopened.elements.get('category-panel-graphics').hidden,false);assert.equal(reopened.elements.get('panel-graphics').open,false);again.dispose();
""")


def test_layout_storage_is_optional_and_only_known_categories_and_boolean_panel_preferences_apply():
    run_js(r"""
const env=environment();env.scope.localStorage={getItem:()=>JSON.stringify({schema:1,category:'unknown',panels:{graphics:'false',accounts:true,unknown:true}}),setItem:()=>{throw new Error('unsupported')}};
const app=api.createSettingsApp(env.scope,env.document,env.timers);
assert.equal(env.elements.get('category-panel-console').hidden,false);assert.equal(env.elements.get('panel-graphics').open,true);assert.equal(env.elements.get('panel-accounts').open,true);
assert.equal(env.posted.length,1);app.dispose();
""")


def test_real_markup_groups_checks_with_diagnostics_and_provides_narrow_and_wide_navigation():
    from html.parser import HTMLParser
    class Structure(HTMLParser):
        def __init__(self): super().__init__(); self.ids={}; self.stack=[]
        def handle_starttag(self,tag,attrs):
            values=dict(attrs)
            if values.get('id'): self.ids[values['id']]=(tag,values,tuple(self.stack))
            if tag not in {'meta','link','input','br','hr','img'}: self.stack.append((tag,values.get('id')))
        def handle_endtag(self,tag):
            if self.stack and self.stack[-1][0]==tag:self.stack.pop()
    parser=Structure();parser.feed((WEB/'index.html').read_text())
    for name in ('startup-checks','history-summary','diagnostics','diagnostics-copy'):
        assert ('details','panel-diagnostics') in parser.ids[name][2]
    for name in ('diagnostics','accounts','official','events','resources'):
        assert parser.ids['panel-'+name][0]=='details' and 'open' not in parser.ids['panel-'+name][1]
    assert 'open' in parser.ids['panel-graphics'][1]
    assert parser.ids['category-console'][1]['role']=='tab'
    assert all('category-panel-'+name in parser.ids for name in ('console','server','users','content','graphics'))
    css=(WEB/'styles.css').read_text()
    assert '.category-navigation' in css and 'orientation: landscape' in css
    assert 'grid-template-columns: 11rem minmax(0, 1fr)' in css
    assert 'overflow-x: auto' in css and 'min-height: 2.8rem' in css


def test_a_drag_on_a_menu_row_does_not_carry_its_words_away():
    """With a mouse, as on a Mac under PlayCover, a drag over a row, a button or a switch selected its text."""
    css = (WEB / "styles.css").read_text()
    none = [line for line in css.splitlines() if "user-select: none" in line]
    assert len(none) == 1 and all(part in none[0] for part in ("button", "label", "summary", "select", ".row", ".switch"))
    assert "input, textarea, output, .hint, code { -webkit-user-select: text; user-select: text; }" in css
    assert "* { -webkit-user-drag: none; }" in css


def test_long_help_is_closed_and_action_consequences_remain_visible():
    from html.parser import HTMLParser
    class Help(HTMLParser):
        def __init__(self):super().__init__();self.stack=[];self.long=[];self.help_ids=[];self.important=[];self.in_p=None
        def handle_starttag(self,tag,attrs):
            values=dict(attrs)
            if tag=='details' and 'help-details' in values.get('class','').split():
                assert 'open' not in values;self.help_ids.append(values['id'])
            if tag=='p':self.in_p=[values,'',any('help-details' in x[1].get('class','').split() for x in self.stack)]
            if tag not in {'meta','link','input','br','hr','img'}:self.stack.append((tag,values))
        def handle_data(self,data):
            if self.in_p:self.in_p[1]+=data
        def handle_endtag(self,tag):
            if tag=='p' and self.in_p:
                values,text,helped=self.in_p
                if values.get('class')=='hint' and not values.get('id') and len(text)>=35:self.long.append(helped)
                if values.get('class')=='hint important':self.important.append((text,helped))
                self.in_p=None
            if self.stack and self.stack[-1][0]==tag:self.stack.pop()
    parser=Help();parser.feed((WEB/'index.html').read_text())
    assert len(parser.help_ids)>=6 and parser.long and all(parser.long)
    assert len(parser.important)==2 and all(not hidden for _,hidden in parser.important)
    assert all(len(text)<=50 for text,_ in parser.important)


def test_letter_size_applies_at_once_is_kept_by_the_app_and_goes_back_when_refused():
    run_js(r"""
const env=environment(),sizes=[];env.scope.idolyTextSize=130;
env.document.documentElement.style={setProperty:(name,value)=>{assert.equal(name,'--text-size');sizes.push(value);}};
const app=api.createSettingsApp(env.scope,env.document,env.timers),select=env.elements.get('text-size');
assert.equal(select.value,'130');assert.deepEqual(sizes,['1.3']);
const sent=()=>env.posted.filter(row=>row.action==='text_size');
select.value='150';select.fire('change');assert.deepEqual(sizes,['1.3','1.5']);
assert.equal(sent().length,1);assert.equal(sent()[0].percent,150);
env.respond(sent()[0],{percent:150});await flush();assert.equal(select.value,'150');
select.value='85';select.fire('change');const refused=sent()[1];
env.scope.idolyServerReply(refused.id,{id:refused.id,ok:false,error:'x'});await flush();
assert.equal(select.value,'150');assert.equal(sizes.at(-1),'1.5');
select.value='500';select.fire('change');assert.equal(sent().length,2);assert.equal(select.value,'150');app.dispose();
""")


def test_the_server_of_another_device_is_saved_shown_and_typed_text_is_kept():
    run_js(r"""
const env=environment(),app=api.createSettingsApp(env.scope,env.document,env.timers),field=id=>env.elements.get(id);
const sent=action=>env.posted.filter(row=>row.action===action),first=status();first.remote_address='';env.respond(env.posted[0],first);await flush();
assert.match(field('remote-state').textContent,/이 기기의 서버/);
field('remote-address').value=' nas.local:9000 ';field('remote-key').value='secret';field('remote-save').fire('click');
assert.equal(sent('save_remote')[0].address,'nas.local:9000');assert.equal(sent('save_remote')[0].key,'secret');
const saved=status();saved.remote_address='nas.local:9000';saved.restart_required=true;field('remote-address').value='nas.local:9000';
env.respond(sent('save_remote')[0],saved);await flush();
assert.equal(field('remote-key').value,'');assert.match(field('remote-state').textContent,/다음에/);assert.equal(field('restart-notice').hidden,false);
// What the host says while the game plays there: it has no settings, no library and no account.
const there=saved=>({...saved,restart_required:false,runtime:{running:true,profile:'',last_error:null,logs:[],grpc_address:'127.0.0.1:1',asset_url:'http://127.0.0.1:2',use:{requests:0,polls:0},remote:{address:'nas.local:9000',state:'connected'}}});
field('refresh').fire('click');env.respond(sent('status').at(-1),there(saved));await flush();
assert.match(field('server-summary').textContent,/다른 기기의 서버에 연결/);assert.match(field('remote-state').textContent,/^nas\.local:9000 · /);
field('remote-address').value='other';field('refresh').fire('click');env.respond(sent('status').at(-1),there(saved));await flush();
assert.equal(field('remote-address').value,'other');app.dispose();
""")
