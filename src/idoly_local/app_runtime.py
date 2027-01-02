"""Shared embedded runtime for the Android server APK and macOS server app.

This entry point imports no grpcio code. Both native launchers run the same
Application engine over the pure-Python HTTP/2 transport and local asset server.
"""
from __future__ import annotations

from collections import deque
from copy import deepcopy
from pathlib import Path
import sys
import threading

_HTTP_COUNTER_LIMIT = 2**53 - 1


# Enable repeated performers and per-place MV outfits in viewing mode on Android and iOS.
# See docs/guest-performers.md for the selection flow and device verification status.
SAME_IDOL_PICK = True


# What this project added to the client asks by itself, also while nobody plays. The rest is the game.
_POLLS = "/client/"


class _StartupSettings:
    def __init__(self, value):
        self._value = dict(value)

    def settings(self):
        return dict(self._value)


class Runtime:
    """Own listeners, threads and a bounded log for one embedded server instance."""

    def __init__(self, profile: str, log_callback=None, *, data_dir=None, history=None, startup_checks=None):
        self.profile = profile
        self._data_dir = Path(data_dir) if data_dir is not None else None
        self._history = history
        self._startup_checks = startup_checks
        self._callback = log_callback
        self._logs = deque(maxlen=200)
        self._log_lock = threading.Lock()
        self._lifecycle_lock = threading.RLock()
        self._grpc = None
        self._asset = None
        self._asset_thread = None
        self._asset_started = False
        self._resources = None
        self._shared_resources = None
        self._shared_resource_store = None
        self._mp4_audio = None
        self._running = False
        self._stopped = False
        self._last_error = None
        self._experimental_main_live = False
        self._media_mode = False
        self._presentation = None
        self._playback = None
        self._render_probe = None
        self._wardrobe_probe = None
        self._media_settings = None
        self._language_settings = None
        self._event_settings = None
        self._payload_lease = None
        self._active_events = None
        self._library = None
        self._last_library_status = None
        self._active_media = None
        self._effective_language = None
        self._resource_translation = None
        self._grpc_address = None
        self._asset_url = None
        from .diagnostics import ClientDiagnostics
        self._diagnostics = ClientDiagnostics(self._log)
        self._transfer_lock = threading.Lock()
        self._transfers = {}
        self._transfer_status = {"active_requests": 0, "path": "", "sent_bytes": 0,
                                 "total_bytes": 0, "status": "idle", "http_status": 0,
                                 "completed_requests": 0, "failed_requests": 0,
                                 "session_bytes_sent": 0}
        self._http_lock = threading.Lock()
        self._use = {"requests": 0, "polls": 0}  # Of this run, so that a launcher can tell when nobody plays.
        self._http_status = {"total_requests": 0, "active_requests": 0,
                             "completed_requests": 0, "failed_requests": 0,
                             "last_request": None, "last_failed_request": None}
        self._http_recent = deque(maxlen=10)

    def _log(self, message):
        # Transport logging contains method paths and fixed diagnostic messages,
        # never protobuf request bodies or authentication metadata.
        line = str(message).replace("\r", " ").replace("\n", " ")[:2000]
        with self._log_lock:
            self._logs.append(line)
        if self._history is not None:
            try:
                self._history.record_log(line)
            except Exception:
                pass  # Observations cannot interrupt game requests.
        if self._callback is not None:
            try:
                self._callback(line)
            except Exception:
                # A UI callback cannot own or terminate the serving threads.
                pass

    def status(self) -> dict:
        """Return a JSON-serializable snapshot for either native launcher's UI."""
        with self._lifecycle_lock:
            result = {"running": self._running, "profile": self.profile,
                      "grpc_address": self._grpc_address, "asset_url": self._asset_url,
                      "last_error": self._last_error}
            result["media_mode"] = self._media_mode
            if self._experimental_main_live:
                from .live_engine import RULESET
                result["experimental_main_live"] = True
                result["live_ruleset"] = RULESET
            library = self._library
            library_active = self._running
            last_library_status = self._last_library_status
        with self._log_lock:
            result["logs"] = list(self._logs)
        result["durable_history"] = self._history.status() if self._history is not None else _disabled_history()
        if self._startup_checks is not None:
            result["startup_checks"] = self._startup_checks.status()
        else:
            from .startup_checks import no_checks
            result["startup_checks"] = no_checks()
        result["account_selection"] = self._account_selection()
        result["client_diagnostics"] = self._diagnostics.status(include_events=False)
        with self._transfer_lock:
            result["asset_transfer"] = dict(self._transfer_status)
        with self._http_lock:
            result["use"] = dict(self._use)
            result["http_requests"] = {**self._http_status,
                "last_request": None if self._http_status["last_request"] is None else dict(self._http_status["last_request"]),
                "last_failed_request": (None if self._http_status["last_failed_request"] is None
                                        else dict(self._http_status["last_failed_request"])),
                "recent_requests": [dict(row) for row in self._http_recent]}
        if self._resources is not None:
            result["resource_transfer"] = self._resources.status()
        result["shared_resources"] = (self._shared_resources.status() if self._shared_resources is not None
                                      else {"schema": 1, "available": False})
        result["mp4_audio"] = (self._mp4_audio.status() if self._mp4_audio is not None
                               else {"schema": 1, "available": False})
        if self._presentation is not None:
            result["presentation"] = self._presentation.status()
        if self._playback is not None:
            result["playback"] = self._playback.status()
        if self._render_probe is not None:
            result["render_probe"] = self._render_probe.status()
        if self._wardrobe_probe is not None:
            result["wardrobe_probe"] = self._wardrobe_probe.status()
        if self._media_settings is not None:
            result["media_options"] = self._media_settings.status()
            if self._active_media is not None:
                result["media_options"]["effective_settings"] = self._active_media.settings()
        if self._event_settings is not None:
            result["event_settings"] = self._event_settings.status(effective=self._active_events)
        if self._language_settings is not None:
            result["language"] = self._language_settings.status()
            result["language"]["effective_language"] = self._effective_language
            if self._resource_translation is not None:
                result["language"]["resource_translation"] = dict(self._resource_translation)
        if library is not None:
            result["resource_library"] = dict(library.status(), active=library_active,
                                              snapshot_state="live")
        elif last_library_status is not None:
            result["resource_library"] = deepcopy(last_library_status)
        return result

    def shared_resources_configuration(self):
        """Trusted native bridge only; private IPC paths never enter diagnostics."""
        with self._lifecycle_lock:
            broker = self._shared_resources if self._running else None
        if broker is not None:
            try:
                return broker.configuration()
            except OSError:
                pass
        return {"schema": 1, "available": False}

    def mp4_configuration(self):
        """Trusted native export bridge; never return private paths over HTTP."""
        with self._lifecycle_lock:
            broker = self._mp4_audio if self._running else None
        if broker is not None:
            try:
                return broker.configuration()
            except OSError:
                pass
        return {"schema": 1, "available": False}

    def diagnostics_snapshot(self) -> dict:
        """Export only safe runtime observations, never profiles or credentials."""
        runtime = self.status()
        if self._history is not None:
            runtime["durable_history"] = self._history.status(full=True)
        return {"schema": 1, "runtime": runtime,
                "client_diagnostics": self._diagnostics.status()}

    def _account_selection(self):
        selected, revision, invalid = self.profile, None, False
        if self._data_dir is not None:
            from .account_manager import selection_status
            value = selection_status(self._data_dir, fallback=self.profile)
            invalid = value["invalid_registry"]
            revision = value["selection_revision"]
            selected = None if invalid else value["selected"]["media" if self._media_mode else "normal"]
        return {"active_profile": self.profile, "selected_for_next_start": selected,
                "selection_revision": revision, "invalid_registry": invalid,
                "restart_required": not invalid and selected != self.profile}

    def clear_history(self):
        """Explicit native action; no game HTTP mutation route is installed."""
        return self._history.clear() if self._history is not None else _disabled_history()

    def _observe_http_request(self, event):
        """Thin HTTP observations; independent of file/resource byte transfers."""
        if not isinstance(event, dict):
            return
        phase, method, status = event.get("phase"), event.get("method"), event.get("http_status")
        identity, elapsed = event.get("request_id"), event.get("elapsed_ms")
        if (phase not in ("received", "responding", "completed", "failed")
                or method not in ("GET", "HEAD", "POST")
                or type(status) is not int or status != 0 and not 100 <= status <= 599
                or type(identity) is not int or not 1 <= identity <= _HTTP_COUNTER_LIMIT
                or type(elapsed) is not int or not 0 <= elapsed <= _HTTP_COUNTER_LIMIT):
            return
        from .assets import _public_http_path
        row = {"request_id": identity, "method": method, "path": _public_http_path(event.get("path")),
               "http_status": status, "phase": phase, "elapsed_ms": elapsed}
        with self._http_lock:
            if phase == "received":
                self._use["polls" if row["path"].startswith(_POLLS) else "requests"] += 1
                for key in ("total_requests", "active_requests"):
                    self._http_status[key] = min(_HTTP_COUNTER_LIMIT, self._http_status[key] + 1)
            elif phase in ("completed", "failed"):
                self._http_status["active_requests"] = max(0, self._http_status["active_requests"] - 1)
                key = "completed_requests" if phase == "completed" else "failed_requests"
                self._http_status[key] = min(_HTTP_COUNTER_LIMIT, self._http_status[key] + 1)
                self._http_recent.append(row)
                if phase == "failed":
                    self._http_status["last_failed_request"] = row
            self._http_status["last_request"] = row
        if phase == "failed" and self._history is not None:
            try:
                self._history.http_failure(row)
            except Exception:
                pass

    def _observe_rpc(self, line):
        with self._http_lock:
            self._use["requests"] += 1
        self._log(line)

    def _observe_transfer(self, event):
        with self._transfer_lock:
            key, phase = event["transfer_id"], event["phase"]
            previous = self._transfers.get(key, 0)
            sent = event["sent_bytes"]
            self._transfer_status["session_bytes_sent"] += max(0, sent - previous)
            self._transfers[key] = sent
            if phase in ("completed", "failed"):
                self._transfers.pop(key, None)
                counter = "completed_requests" if phase == "completed" else "failed_requests"
                self._transfer_status[counter] += 1
            self._transfer_status.update(active_requests=len(self._transfers), path=event["path"],
                                         sent_bytes=sent, total_bytes=event["total_bytes"],
                                         status=phase, http_status=event["http_status"])
        if phase in ("completed", "failed"):
            word = "완료" if phase == "completed" else "중단"
            self._log(f"마스터 파일 전송 {word}: {event['path']} · {sent}/{event['total_bytes']} 바이트")

    def stop(self):
        """Stop both listeners and release their ports; repeated calls are safe."""
        with self._lifecycle_lock:
            if self._stopped:
                return
            self._running = False
            failures = []
            # Retire private IPC capabilities before their shared input store.
            # Already advertised private bundles/exports remain for async Unity.
            for broker in (self._mp4_audio, self._shared_resources):
                if broker is None:
                    continue
                try:
                    broker.close()
                except Exception as error:
                    failures.append(error)
            if self._shared_resource_store is not None:
                try:
                    self._shared_resource_store.close()
                except Exception as error:
                    failures.append(error)
            if self._library is not None:
                try:
                    self._library.close()
                    # Closing cancels asynchronously. Preserve the observed job
                    # counts/state without retaining catalogs or claiming that
                    # cancellation has already finished.
                    self._last_library_status = dict(deepcopy(self._library.status()),
                                                     active=False, snapshot_state="stopped")
                    self._library = None
                except Exception as error:
                    failures.append(error)
            if self._grpc is not None:
                try:
                    self._grpc.stop()
                    self._grpc = None
                except Exception as error:
                    failures.append(error)
            if self._asset is not None:
                try:
                    gateway = getattr(self._asset, "octo_gateway", None)
                    if gateway is not None:
                        gateway.close()
                    if self._asset_started:
                        self._asset.shutdown()
                    self._asset.server_close()
                    if self._asset_thread is not None and self._asset_thread is not threading.current_thread():
                        self._asset_thread.join(timeout=5)
                        if self._asset_thread.is_alive():
                            raise RuntimeError("Asset server thread did not stop")
                    self._asset = None
                    self._asset_thread = None
                    self._asset_started = False
                except Exception as error:
                    failures.append(error)
            if not failures and self._payload_lease is not None:
                try:
                    self._payload_lease.close()
                    self._payload_lease = None
                except Exception as error:
                    failures.append(error)
            self._stopped = not failures
            if failures:
                self._last_error = "Server cleanup failed; retry Stop"
                self._running = bool(
                    (self._grpc is not None and self._grpc.running)
                    or (self._asset_thread is not None and self._asset_thread.is_alive())
                )
            else:
                self._last_error = None
        if failures:
            self._log(self._last_error)
            if self._history is not None:
                self._history.flush()
            raise RuntimeError(self._last_error) from failures[0]
        self._log("Local server stopped")
        if self._startup_checks is not None:
            self._startup_checks.stopped()
        if self._history is not None:
            self._history.close()


def _disabled_history():
    return {"schema": 1, "available": False, "load_state": "unavailable",
            "persistence": "unavailable", "last_write_error": None, "current_run": None,
            "retained_records": 0, "total_records": 0, "records": [],
            "last_failure": None, "last_startup": None}


def server_settings_status(data_dir):
    """Read prior observations without opening a profile, starting a run or writing."""
    from .runtime_history import stored_status
    from .startup_checks import no_checks
    history = stored_status(data_dir)
    checks = deepcopy(history["last_startup"]) if history["last_startup"] is not None else no_checks()
    if checks["scope"] != "not_run":
        checks["scope"] = "previous_run"
    return {"durable_history": history, "startup_checks": checks}


def record_startup_failure(data_dir, error, stage="catalog"):
    """Observe a native payload-preparation failure before start() was entered.

    Callers must not call this for an exception already observed by start().
    A failed diagnostic write never replaces the original startup exception.
    The return value can be shown immediately even when its file is unavailable.
    """
    import re
    import uuid
    from .runtime_history import PersistentHistory, timestamp
    from .startup_checks import StartupChecks, failure_code
    safe_stage = stage if stage in ("account", "catalog", "protocol", "master", "storage",
                                    "http", "grpc", "resources") else "catalog"
    history = None
    try:
        root = Path(data_dir)
        if not root.is_absolute() or root.is_symlink():
            raise ValueError("Observation storage is unavailable")
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not root.is_dir() or root.is_symlink():
            raise ValueError("Observation storage is unavailable")
        history = PersistentHistory(root)
        checks = StartupChecks(history)
        history.record("lifecycle", "startup_requested")
        checks.failed(safe_stage, error)
        history.startup_failure(safe_stage, error, failure_code(error))
        history.close()
        return {"durable_history": history.status(full=True), "startup_checks": checks.status()}
    except Exception:
        if history is not None:
            try:
                history.close()
            except Exception:
                pass
        # No app-owned writable directory is available. Still report the
        # original fixed failure identity in memory, without its path/message.
        when, identity = timestamp(), uuid.uuid4().hex
        name = type(error).__name__
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]{0,127}", name) is None:
            name = "Exception"
        code = failure_code(error)
        row = {"sequence": 1, "timestamp": when, "run_id": identity,
               "kind": "startup_failure", "code": code, "stage": safe_stage, "error_type": name}
        checks = {"schema": 1, "scope": "current_run", "run_id": identity,
            "started_at": when, "updated_at": when, "state": "blocked", "gameplay_verified": False,
            "checks": [{"id": safe_stage, "state": "blocked", "code": code}]}
        unavailable = _disabled_history()
        unavailable.update(last_write_error="history_io", current_run=identity, retained_records=1,
                           total_records=1, records=[row], last_failure=row, last_startup=checks)
        return {"durable_history": unavailable, "startup_checks": checks}


def clear_server_history(data_dir):
    """Explicit native clear while no owned Runtime is active."""
    from .runtime_history import PersistentHistory
    history = PersistentHistory(data_dir)
    try:
        history.clear()
    finally:
        history.close()
    return server_settings_status(data_dir)["durable_history"]


def _profile_fixture_directory(root, profile, legacy_profile, media_mode):
    """Keep historical captures bound to the launcher's original fallback slot.

    Captured responses are developer overrides, separate from portable account
    SQLite state. New account slots must never inherit another slot's captures.
    """
    if profile == legacy_profile:
        return root / ("media-fixtures" if media_mode else "fixtures")
    import hashlib
    identity = hashlib.sha256(profile.encode("utf-8")).hexdigest()
    base = root / "account-fixtures"
    mode = base / ("media" if media_mode else "normal")
    selected = mode / identity
    for directory in (base, mode, selected):
        if directory.is_symlink():
            raise ValueError("Account fixture storage must be a regular directory")
        directory.mkdir(mode=0o700, exist_ok=True)
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError("Account fixture storage must be a regular directory")
    return selected


def start(data_dir, profile="sandbox", log_callback=None, *,
          grpc_host="127.0.0.1", grpc_port=50051,
          asset_host="127.0.0.1", asset_port=8080, aes_cbc=None,
          experimental_main_live=False, live_engine_library=None, live_engine=None,
          download_missing_resources=True, resource_fetcher=None, media_mode=False,
          resource_platform="android", resource_cache_dir=None,
          shared_resource_dir=None) -> Runtime:
    """Start the local game engine and asset server without blocking the UI.

    ``data_dir`` contains ``protocol/idolypride-6.1.1.pb`` and
    ``original-master/{master-tag.json,assets/master/*}``, plus the curated
    ``master-json/`` catalog used by the game engine. A local ``state.db``
    and optional ``fixtures/`` live beside those bundles. Existing profile
    snapshots are preserved. Port zero is available for lifecycle tests.

    ``aes_cbc``, when supplied, configures the launcher's Java AES bridge before
    the engine is imported. An already configured backend is preserved when it
    is omitted. The macOS launcher uses the normal Python AES backend.
    ``live_engine`` replaces ``live_engine_library`` for the iOS host, which
    must not load native code before the first live.
    """
    if type(experimental_main_live) is not bool:
        raise ValueError("Experimental main live must be an explicit boolean")
    if type(download_missing_resources) is not bool:
        raise ValueError("Resource downloads must be an explicit boolean")
    if type(media_mode) is not bool:
        raise ValueError("Media mode must be an explicit boolean")
    from .octo_runtime import _platform_archive
    _platform_archive(resource_platform)
    if resource_fetcher is not None and not callable(resource_fetcher):
        raise ValueError("Resource fetcher must be callable")
    if resource_cache_dir is not None:
        resource_cache_dir = Path(resource_cache_dir)
        if not resource_cache_dir.is_absolute() or resource_cache_dir.is_symlink():
            raise ValueError("Resource cache directory must be an absolute regular directory")
    if shared_resource_dir is not None:
        # Only unified native launchers may supply getFilesDir/Application
        # Support. A user-selected Downloads/resource path is not this root.
        shared_resource_dir = Path(shared_resource_dir)
        if not shared_resource_dir.is_absolute():
            raise ValueError("Shared resource IPC requires trusted app-private storage")
    if not isinstance(profile, str) or not profile.strip():
        raise ValueError("A nonempty local profile is required")
    if log_callback is not None and not callable(log_callback):
        raise ValueError("Log callback must accept one message string")
    legacy_profile = profile
    root = Path(data_dir).resolve()
    from .runtime_history import PersistentHistory
    from .startup_checks import StartupChecks, failure_code
    history = PersistentHistory(root)
    checks = StartupChecks(history)
    history.record("lifecycle", "startup_requested")
    try:
        from .account_manager import selected_profile
        profile = selected_profile(root, media_mode, fallback=profile)
        checks.record("account", "ready", "selection_ready")
    except Exception as error:
        checks.record("account", "blocked", "selection_invalid")
        checks.state("blocked")
        history.startup_failure("account", error, "selection_invalid")
        history.close()
        raise
    runtime = None
    stage = "startup"
    try:
        runtime = Runtime(profile, log_callback, data_dir=root, history=history, startup_checks=checks)
        stage = "catalog"
        from .public_payload import acquire_payload_read_lease
        runtime._payload_lease = acquire_payload_read_lease(root)
        runtime._media_mode = media_mode
        from .presentation import PresentationState
        runtime._presentation = PresentationState(root / "client-presentation.json")
        from .playback import PlaybackState
        runtime._playback = PlaybackState(root / "client-playback.json")
        from .render_probe import RenderProbeState
        runtime._render_probe = RenderProbeState()
        from .wardrobe_diagnostics import WardrobeDiagnostics
        runtime._wardrobe_probe = WardrobeDiagnostics(runtime._log)
        from .media_settings import MediaSettingsState
        runtime._media_settings = MediaSettingsState(root / "client-media.json")
        from .language_settings import LanguageSettingsState
        runtime._language_settings = LanguageSettingsState(root / "client-language.json")
        from .event_settings import EventSettingsState, freeze_event_settings
        runtime._event_settings = EventSettingsState(root, media_mode=media_mode)
        runtime._active_events = freeze_event_settings(root, media_mode=media_mode)
        runtime._active_media = _StartupSettings(runtime._media_settings.settings())
        runtime._effective_language = runtime._language_settings.settings()["language"]
        # Imports stay inside startup so launchers can extract bundled data and
        # configure their platform's codec before loading the application engine.
        if aes_cbc is not None:
            from .codec import configure_aes
            configure_aes(aes_cbc)
        from .application import Application
        from .assets import create_asset_server, prepare_master_tag, select_master_tag
        from .catalog import FixtureStore
        from .h2_server import create_server
        from .gameplay import (repair_starter_home_positions, repair_starter_inventory,
                               repair_starter_roster, repair_starter_card_level_mission,
                               seed_starter_profile)
        from .runtime_facts import RuntimeFacts
        from .startup_cache import load_startup_schema
        from .state import State

        facts = RuntimeFacts()  # Reaches the features as context.runtime.
        facts.language = runtime._effective_language
        stage = "storage"
        checks.storage(root, resource_cache_dir)
        stage = "catalog"
        master_dir = root / "master-json"
        if not master_dir.is_dir():
            raise ValueError("Bundled master-json catalog is missing")
        checks.record("catalog", "ready", "catalog_present")
        stage = "protocol"
        schema_path = root / "protocol" / "idolypride-6.1.1.pb"
        schema = load_startup_schema(schema_path)
        checks.protocol(schema, schema_path)
        stage = "master"
        archive = root / "original-master"
        master_tag = select_master_tag(archive / "master-tag.json", media_mode=media_mode)
        from .language_settings import select_language_tag
        master_tag = select_language_tag(master_tag, runtime._effective_language)
        from .master_sort import select_sorted_master_tag
        master_tag = select_sorted_master_tag(master_tag, runtime._active_media.settings())
        if not media_mode:
            from .client_master_patch import reopen_conditions
            master_tag = reopen_conditions(master_tag, archive / "assets" / "master", facts)
            if not facts.reopened_conditions:
                runtime._log("조건 마스터의 사본을 준비하지 못해 기간이 끝난 가챠는 열지 않습니다.")
        from .new_songs import open_songs
        known_tag, master_tag = master_tag, open_songs(
            schema, master_tag, archive / "assets" / "master", master_dir, runtime._effective_language,
            media_mode=media_mode, mv_sort=runtime._active_media.settings()["mv_sort"], aes_cbc=aes_cbc)
        if master_tag == known_tag:
            runtime._log("신곡 마스터의 사본을 준비하지 못해 신곡은 제공하지 않습니다.")
        guests, guest_tiles = False, threading.Event()
        if not media_mode:
            loaded = sys.modules.get(__package__ + ".guest_performers")
            if loaded is not None:  # The viewing account ran before in this process.
                loaded.close_guests(master_dir)
        if media_mode:
            from .guest_performers import open_guests
            media_tag, master_tag = master_tag, open_guests(
                schema, master_tag, archive / "assets" / "master", master_dir, runtime._effective_language,
                aes_cbc=aes_cbc, mods=(root, resource_platform))
            guests = master_tag != media_tag
            if not guests:
                runtime._log("의상 마스터의 사본을 준비하지 못해 게스트 의상은 제공하지 않습니다.")
            # Detect incomplete/invalid media data before inventory seeding.
            # The final response is rebased to the bound HTTP port below.
            prepare_master_tag(schema, master_tag, archive / "assets" / "master", "http://127.0.0.1")
        stage = "account"
        if guests:
            from .guest_performers import CHOICES_NAME, GuestState
            state = GuestState(root / "media-state.db", schema, master_dir, root / CHOICES_NAME, guest_tiles.is_set)
        else:
            state = State(root / ("media-state.db" if media_mode else "state.db"))
        media_scenes = None
        if media_mode:
            from .media_runtime import prepare_media_profile
            media_scenes = prepare_media_profile(state, schema, profile, master_dir)
            runtime._log("감상용 전체 해금 프로필을 준비했습니다.")
        elif state.snapshot(profile) is None:
            seed_starter_profile(state, schema, profile, master_dir)
            runtime._log("Created local profile " + profile)
        else:
            if repair_starter_roster(state, schema, profile, master_dir):
                runtime._log("홈 표시용 기본 캐릭터 데이터를 보완했습니다.")
            if repair_starter_home_positions(state, schema, profile, master_dir):
                runtime._log("기본 홈 배치의 중복 캐릭터를 보완했습니다.")
            if repair_starter_inventory(state, schema, profile, master_dir):
                runtime._log("기본 카드·아이템과 유닛 편성을 준비했습니다.")
            if repair_starter_card_level_mission(state, schema, profile, master_dir):
                runtime._log("기본 카드 레벨 달성 미션을 준비했습니다.")
            runtime._log("Loaded local profile " + profile)
        stage = "http"
        runtime._asset = create_asset_server(asset_host, asset_port, archive / "assets",
                                             diagnostics=runtime._diagnostics,
                                             transfer_callback=runtime._observe_transfer,
                                             runtime_status_callback=runtime.diagnostics_snapshot,
                                             presentation=runtime._presentation, playback=runtime._playback,
                                             render_probe=runtime._render_probe,
                                             media_settings=runtime._active_media,
                                             wardrobe_probe=runtime._wardrobe_probe,
                                             http_request_callback=runtime._observe_http_request)
        bound_asset_host, bound_asset_port = runtime._asset.server_address[:2]
        # The two apps serve on their own loopback interface. A wildcard bind,
        # if selected for diagnostics, must still advertise a concrete address.
        asset_url_host = "127.0.0.1" if bound_asset_host in ("0.0.0.0", "") else bound_asset_host
        if ":" in asset_url_host:
            asset_url_host = "[" + asset_url_host + "]"
        runtime._asset_url = f"http://{asset_url_host}:{bound_asset_port}"
        stage = "resources"
        from .octo_runtime import create_octo_gateway, resource_cache_root
        from .mod_service import ModService, installed_rows, pack_names
        mods = ModService(root, resource_platform, log=runtime._log, beside=guests,
            tables=lambda table: installed_rows(master_dir, table),
            names=lambda table: pack_names(schema, master_tag, archive / "assets" / "master", table, root / ".mod-names.plain", aes_cbc))
        gateway, runtime._resources = create_octo_gateway(
            root, runtime._asset_url, aes_cbc=aes_cbc, fetcher=resource_fetcher,
            allow_downloads=download_missing_resources, log_callback=runtime._log,
            platform=resource_platform, resource_cache_dir=resource_cache_dir,
            language=runtime._effective_language, mods=mods.layer)
        mods.attach(gateway, runtime._effective_language)
        runtime._asset.mods = mods
        if gateway is not None:
            layer = gateway.translation_layer
            runtime._resource_translation = {"language": runtime._effective_language,
                "prepared": layer is not None, "revision": gateway.manifest.revision,
                "coverage": dict(layer.report["coverage"]) if layer is not None else {},
                "fallback": "original_japanese"}
        # Install the gateway only after binding has selected the actual port,
        # and before any HTTP serving thread is started.
        runtime._asset.octo_gateway = gateway
        if shared_resource_dir is not None and gateway is not None:
            from .shared_resource_broker import SharedResourceBroker
            from .shared_resource_store import SharedResourceStore
            try:
                runtime._shared_resource_store = SharedResourceStore(gateway.manifest, gateway.cache)
            except (OSError, ValueError):
                runtime._log("Shared resource file access unavailable; using local HTTP resources")
            if runtime._shared_resource_store is not None:
                try:
                    runtime._shared_resources = SharedResourceBroker(runtime._shared_resource_store, shared_resource_dir)
                except (OSError, ValueError):
                    runtime._log("Shared resource file access unavailable; using local HTTP resources")
                from .mp4_audio_broker import MP4AudioBroker
                try:
                    runtime._mp4_audio = MP4AudioBroker(runtime._shared_resource_store, shared_resource_dir)
                except (OSError, ValueError):
                    runtime._log("Private MV audio preparation unavailable")
                if runtime._shared_resources is None and runtime._mp4_audio is None:
                    runtime._shared_resource_store.close()
                    runtime._shared_resource_store = None
        from .resource_library import ResourceLibrary
        runtime._library = ResourceLibrary.from_data_dir(root, base_url=runtime._asset_url,
            aes_cbc=aes_cbc, fetcher=resource_fetcher, active_gateway=gateway,
            resource_cache_dir=resource_cache_dir)
        if resource_cache_dir is not None:
            runtime._log("게임 리소스를 선택한 리소스 보관 폴더에서 직접 제공합니다.")
        # Installed before any serving thread starts, just like the gateway.
        # The handler reads this bound attribute for export/status commands.
        runtime._asset.resource_library = runtime._library
        stage = "master"
        master_response = prepare_master_tag(schema, master_tag,
                                             archive / "assets" / "master", runtime._asset_url)
        checks.master(schema, master_response)
        checks.resources(runtime._resources, download_missing_resources)
        if media_mode:
            runtime._log("감상 촬영용 의상 제한 해제 마스터를 제공합니다.")
        stage = "account"
        fixture_dir = _profile_fixture_directory(root, profile, legacy_profile, media_mode)
        fixtures = FixtureStore(fixture_dir, schema)
        live_options = {}
        if experimental_main_live:
            if live_engine is None:
                from .live_engine import NativeLiveEngine
                if live_engine_library is None:
                    library_name = "libidoly_live.dylib" if sys.platform == "darwin" else "libidoly_live.so"
                    live_engine_library = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / library_name
                live_engine = NativeLiveEngine(Path(live_engine_library))
            live_options = {"experimental_main_live": True, "live_engine": live_engine}
        from .love import load_text_pack
        text_pack = load_text_pack(resource_cache_root(root, resource_cache_dir),
            language=runtime._effective_language, platform=resource_platform) or {"generic": {}, "phone": {}}
        from .phone_subtitles import PhoneSubtitles
        try:
            runtime._asset.phone_subtitles = PhoneSubtitles(text_pack["phone"])
        except ValueError:
            runtime._asset.phone_subtitles = PhoneSubtitles()
            runtime._log("Phone subtitles unavailable; calls keep their original screen")
        # A further tap on a chosen idol adds her to another place of a 3D MV only in
        # the viewing mode, where a cast changes nothing of an account.
        runtime._asset.same_idol_pick = SAME_IDOL_PICK and media_mode
        runtime._asset.guest_tiles = guest_tiles if guests else None
        from .photo_store import PictureFiles
        facts.photo_pictures = runtime._asset.photo_pictures = PictureFiles(
            root, state, schema, profile, media_mode, log=runtime._log)
        media_options = {"media_settings": runtime._active_media.settings}
        if media_mode:
            media_options.update(media_mode=True, photo_scene_access=media_scenes)
        application = Application(schema, state, fixtures, profile=profile, master_response=master_response,
                                  master_dir=master_dir, event_settings=runtime._active_events,
                                  love_display_text=text_pack["generic"], runtime=facts,
                                  **media_options, **live_options)
        runtime._experimental_main_live = experimental_main_live
        if experimental_main_live:
            more = "" if media_mode else ", 데일리·하이스코어 라이브, VENUS 타워·배틀, 매니저 연수, 이미지 트레이닝"
            runtime._log("라이브 실험 기능 사용: 메인 영역 1~125" + more + " · 로컬 계산 규칙")
        stage = "grpc"
        runtime._grpc = create_server(application, host=grpc_host, port=grpc_port, log_callback=runtime._observe_rpc)
        runtime._grpc_address = f"{runtime._grpc.address[0]}:{runtime._grpc.address[1]}"
        runtime._asset_thread = threading.Thread(target=runtime._asset.serve_forever,
                                                  name=f"idoly-assets-{bound_asset_port}", daemon=True)
        runtime._asset_thread.start()
        runtime._asset_started = True
        stage = "http"
        checks.http_listener(runtime, bound_asset_port)
        stage = "grpc"
        runtime._grpc.start()
        checks.grpc_listener(runtime)
        runtime._running = True
        checks.state("ready")
        history.record("lifecycle", "server_ready")
        runtime._log("Local gRPC server ready at " + runtime._grpc_address)
        runtime._log("Local assets ready at " + runtime._asset_url)
        return runtime
    except Exception as error:
        checks.failed(stage, error)
        history.startup_failure(stage, error, failure_code(error))
        if runtime is not None:
            runtime._last_error = "Startup failed: " + str(error)
            runtime._log(runtime._last_error)
            try:
                runtime.stop()
            except Exception:
                # Preserve the original reason while trying both cleanups.
                pass
        history.close()
        raise
