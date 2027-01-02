"""The server on a NAS (docker/server.py) and the apps that play on it (relay.py)."""
import base64
import http.client
import importlib.util
import json
from pathlib import Path
import re
import socket
import sys
import threading
import time
from types import SimpleNamespace
import tomllib
import zipfile

import pytest

from idoly_local import relay
from idoly_local.ios_host import PortParams, _Host

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("nas_server", ROOT / "docker/server.py")
nas = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(nas)
GOOD = {"192.168.0.10": ("192.168.0.10", 8090), " nas.local:9000 ": ("nas.local", 9000), "http://192.168.0.10:8090/": ("192.168.0.10", 8090), "[fe80::1]:81": ("fe80::1", 81), "a": ("a", 8090)}
WRONG = ("", "a b", "nas:0", "nas:70000", "fe80::1", "https://nas", "nas/x", "-nas", "nas:", "user@nas", "a\nb")


class Inside:
    """Stands for the server inside: it answers every piece with its own name and the piece in capitals."""

    def __init__(self, name):
        self.name, self.seen = name, []
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            try:
                link, _ = self.listener.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(link,), daemon=True).start()

    def _serve(self, link):
        with link:
            while piece := link.recv(65536):
                self.seen.append(piece)
                if piece.startswith((b"GET ", b"POST ")):
                    link.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\nX-Kept: 1\r\nConnection: close\r\n\r\npage")
                    return
                link.sendall(self.name + piece.upper())
            link.sendall(b"end")  # Reached only when the other side has finished but still listens.


@pytest.fixture
def door(tmp_path):
    inside = {name: Inside(name.encode()) for name in relay.SERVICES}
    app = SimpleNamespace(password="비밀 1", ports=PortParams(inside["grpc"].port, inside["files"].port), pages=ROOT / "ios-unified/web", data=tmp_path / "server",
                          command=lambda request: {"id": request["id"], "ok": True, "result": {}}, inside=inside)
    (app.data / "imports").mkdir(parents=True)
    (app.data / "tmp/exports").mkdir(parents=True)
    with nas.Door(("127.0.0.1", 0), app) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield server
        server.shutdown()
        for one in inside.values():
            one.listener.close()


def _remote(door, tmp_path, password="비밀 1"):
    return relay.Remote(tmp_path, f"127.0.0.1:{door.server_address[1]}", password, grpc_port=0, asset_port=0)


def _port(remote, service):
    return remote._listeners[service].getsockname()[1]


def _until(check):
    for _ in range(300):
        if check():
            return True
        time.sleep(.01)
    return False


def test_an_address_is_read_the_same_way_by_both_apps():
    source = (ROOT / "android-server/app/src/main/java/game/qualiarts/idolypride/localserver/MainActivity.java").read_text()
    java = re.search(r'REMOTE_FORM = java\.util\.regex\.Pattern\.compile\(\s*"(.*)"\);', source)[1].replace("\\\\", "\\")
    for text, wanted in GOOD.items():
        assert relay.parse(text) == wanted and re.fullmatch(java, text.strip())
    for text in WRONG:
        with pytest.raises(ValueError):
            relay.parse(text)
        assert not re.fullmatch(java, text) or text.startswith("nas:")  # Java leaves the range of the port to the server.


def test_the_saved_address_is_kept_and_can_go(tmp_path):
    assert relay.read(tmp_path) is None
    relay.write(tmp_path, " nas:9000 ", "비밀")
    assert relay.read(tmp_path) == {"address": "nas:9000", "password": "비밀"}
    with pytest.raises(ValueError):
        relay.write(tmp_path, "no way", "x")
    assert relay.read(tmp_path)["address"] == "nas:9000"
    relay.write(tmp_path, "", "")
    assert relay.read(tmp_path) is None and list(tmp_path.iterdir()) == []
    (tmp_path / relay.FILE).write_text("{")
    assert relay.read(tmp_path) is None


def test_a_game_reaches_both_services_through_the_one_port(door, tmp_path):
    remote = _remote(door, tmp_path)
    try:
        assert _until(lambda: remote.status()["remote"]["state"] == "connected") and remote.running
        for service in relay.SERVICES:
            with socket.create_connection(("127.0.0.1", _port(remote, service)), timeout=5) as link:
                link.sendall(b"hello")
                assert link.recv(64) == service.encode() + b"HELLO"
                link.shutdown(socket.SHUT_WR)
                assert link.recv(64) == b"end" and link.recv(64) == b""
        status = remote.status()
        assert status["running"] and status["use"]["requests"] == 1 and status["grpc_address"].endswith(str(_port(remote, "grpc")))
        assert door.app.password not in json.dumps(status, ensure_ascii=False)
        with socket.create_connection(("127.0.0.1", _port(remote, "grpc")), timeout=5) as link:
            link.sendall(b"a")
            link.recv(64)
            remote.stop()
            assert link.recv(64) in (b"", b"end")
        assert not remote.running and _until(lambda: not remote._links)
    finally:
        remote.stop()


def test_a_wrong_password_and_a_missing_server_are_told_apart(door, tmp_path, monkeypatch):
    monkeypatch.setattr(nas, "PAUSE", 0)
    remote = _remote(door, tmp_path, "wrong")
    try:
        assert _until(lambda: remote.status()["remote"]["state"] == "refused")
        with socket.create_connection(("127.0.0.1", _port(remote, "files")), timeout=5) as link:
            assert link.recv(8) == b""
        assert door.app.inside["files"].seen == [] and remote.running
    finally:
        remote.stop()
    with socket.create_server(("127.0.0.1", 0)) as gone:
        free = gone.getsockname()[1]
    remote = relay.Remote(tmp_path, f"127.0.0.1:{free}", "", grpc_port=0, asset_port=0)
    assert _until(lambda: remote.status()["remote"]["state"] == "unreachable")
    remote.stop()


def _ask(door, method, path, *, password="비밀 1", body=None, **headers):
    link = http.client.HTTPConnection("127.0.0.1", door.server_address[1], timeout=10)
    if password is not None:
        headers["Authorization"] = "Basic " + base64.b64encode(f"x:{password}".encode()).decode()
    link.request(method, path, body, {name.replace("_", "-"): value for name, value in headers.items()})
    answer = link.getresponse()
    raw = answer.read()
    link.close()
    return answer, raw


def test_a_browser_needs_the_password_and_another_site_cannot_use_it(door, monkeypatch):
    monkeypatch.setattr(nas, "PAUSE", 0)
    for path in ("/", "/client/mods/app/", "/download/x", "/app.js"):
        for password in (None, "", "wrong"):
            answer, _ = _ask(door, "GET", path, password=password)
            assert answer.status == 401 and "Basic" in answer.getheader("WWW-Authenticate")
    answer, page = _ask(door, "GET", "/")
    assert answer.status == 200 and page.index(b"nas.js") < page.index(b"app.js") and b"connect-src 'self'" in page
    assert _ask(door, "POST", "/command", body="{}")[0].status == 403
    assert _ask(door, "POST", "/upload", body="x")[0].status == 403
    answer, raw = _ask(door, "POST", "/command", body='{"id":4,"action":"status"}', X_Idoly="1")
    assert answer.status == 200 and json.loads(raw)["id"] == 4
    assert _ask(door, "GET", "/../docker/server.py")[0].status == 404


def test_the_editor_sees_the_host_it_answers_to(door):
    answer, raw = _ask(door, "POST", "/client/mods/x?y=1", body="body", X_Idoly_Mods="1")
    assert raw == b"page" and answer.getheader("X-Kept") == "1"
    sent = b"".join(door.app.inside["files"].seen)
    assert sent.startswith(b"POST /client/mods/x?y=1 HTTP/1.1\r\n") and f"Host: 127.0.0.1:{door.app.ports.asset_port}\r\n".encode() in sent
    assert b"X-Idoly-Mods: 1" in sent and b"Authorization" not in sent


def test_an_upload_is_kept_whole_and_a_download_only_by_its_own_name(door):
    answer, raw = _ask(door, "POST", "/upload", body=b"z" * 100_000, X_Idoly="1")
    name = json.loads(raw)["upload"]
    assert nas.UPLOAD.match(name) and (door.app.data / "imports" / name).read_bytes() == b"z" * 100_000
    good = "IdolyPride-Account-" + "a" * 32 + ".zip"
    (door.app.data / "tmp/exports" / good).write_bytes(b"zip")
    (door.app.data / "tmp/exports/other.zip").write_bytes(b"no")
    answer, raw = _ask(door, "GET", "/download/" + good)
    assert raw == b"zip" and good in answer.getheader("Content-Disposition")
    assert _ask(door, "GET", "/download/other.zip")[0].status == _ask(door, "GET", "/download/../other.zip")[0].status == 404


def _app_file(path, folder, data=b"data"):
    with zipfile.ZipFile(path, "w") as archive:
        for name in nas.PACKS:
            archive.writestr(f"{folder}/{name}", data + name.encode())
        archive.writestr("lib/other.so", b"no")


def test_the_data_comes_out_of_the_app_file_once(tmp_path):
    said, bundle = [], tmp_path / "bundle"
    with pytest.raises(SystemExit):
        nas.unpack(tmp_path, bundle, said.append)
    _app_file(tmp_path / "a.apk", "assets")
    assert nas.unpack(tmp_path, bundle, said.append) == "android" and len(said) == 1
    assert (bundle / "ServerData.zip").read_bytes() == b"dataServerData.zip"
    pin = json.loads((bundle / "bundledTranslations.json").read_text())
    assert pin == {"schema": 1, "platform": "android", **nas.identity(bundle / "bundledTranslations.zip")}
    assert nas.unpack(tmp_path, bundle, said.append) == "android" and len(said) == 1
    (tmp_path / "a.apk").unlink()
    assert nas.unpack(tmp_path, bundle, said.append) == "android" and len(said) == 1
    _app_file(tmp_path / "b.apk", "assets", b"new")
    assert nas.unpack(tmp_path, bundle, said.append) == "android" and (bundle / "ServerData.zip").read_bytes().startswith(b"new")
    (tmp_path / "b.apk").unlink()
    _app_file(tmp_path / "c.ipa", "Payload/IDOLY PRIDE.app/LocalServer")
    with pytest.raises(SystemExit):  # The accounts there belong to the other game.
        nas.unpack(tmp_path, bundle, said.append)
    assert nas.unpack(tmp_path, tmp_path / "fresh", said.append) == "ios"
    with zipfile.ZipFile(tmp_path / "d.apk", "w") as archive:
        archive.writestr("assets/else", b"")
    with pytest.raises(SystemExit):
        nas.unpack(tmp_path, tmp_path / "again", said.append)


def test_the_page_gets_no_path_and_cannot_send_one(tmp_path):
    asked, replies = [], {}
    server = nas.Server.__new__(nas.Server)
    server.platform, server.data = "android", tmp_path
    (tmp_path / "tmp/exports").mkdir(parents=True)
    old = tmp_path / "tmp/exports" / ("IdolyPride-Account-" + "b" * 32 + ".zip")
    old.write_bytes(b"x")
    server.host = SimpleNamespace(command=lambda raw: asked.append(json.loads(raw)) or json.dumps({"id": 1, "ok": True, "result": replies}))
    for action in ("official_inspect", "mp4_start", "save_remote", "launch_settings_barrier", None, 3):
        assert server.command({"id": 1, "action": action})["ok"] is False
    for request in ({"action": "status", "path": "/etc"}, {"action": "status", "upload": "x"}, {"action": "accounts_preview"}, {"action": "accounts_preview", "upload": "../x.zip"}):
        assert server.command({"id": 1, **request})["ok"] is False
    assert asked == []
    name = "01234567-89AB-CDEF-0123-456789ABCDEF.zip"
    server.command({"id": 1, "action": "accounts_preview", "upload": name})
    assert asked[-1] == {"id": 1, "action": "accounts_preview", "path": str(tmp_path / "imports" / name)}
    replies.update(paths={"imports": "/x"}, output_path="/data/x/y.zip", ready=True, resource_operation={"ready": False, "output_path": "/data/z.zip"})
    result = server.command({"id": 1, "action": "accounts_export"})["result"]
    assert result["download"] == "y.zip" and result["resource_operation"]["download"] is None and "/data" not in json.dumps(result) and "paths" not in result
    assert not old.exists()


def test_the_ios_app_plays_there_after_its_next_start(door, tmp_path):
    bridge = SimpleNamespace(aes_cbc=lambda *_: b"", open_url=lambda *_a, **_k: None, post_event=lambda _raw: None)
    host = _Host(bridge=bridge, installer=lambda *_a, **_k: None, translation_installer=lambda *_a, **_k: None)
    bundle = tmp_path / "app/LocalServer"
    bundle.mkdir(parents=True)
    data, resources = tmp_path / "state", tmp_path / "files"
    data.mkdir()
    relay.write(data, f"127.0.0.1:{door.server_address[1]}", "비밀 1")
    ports = []
    for _ in range(2):
        with socket.create_server(("127.0.0.1", 0)) as free:
            ports.append(free.getsockname()[1])
    status = host.start(bundle, data, resources, ports=PortParams(*ports))
    try:
        assert status["running"] and status["remote_address"] and not status["restart_required"], status
        with socket.create_connection(("127.0.0.1", ports[0]), timeout=5) as link:
            link.sendall(b"hi")
            assert link.recv(16) == b"grpcHI"
        assert host.mp4_configuration() == host.shared_resources_configuration() == {"schema": 1, "available": False}
        say = lambda **fields: json.loads(host.command(json.dumps({"id": 1, "action": "save_remote", **fields})))
        assert say(address="a b", key="")["error"]["code"] == "remote_address_invalid"
        result = say(address="", key="")["result"]
        assert result["remote_address"] == "" and result["restart_required"] and result["runtime"]["remote"]["state"] == "connected"
    finally:
        host.close()


def test_the_android_app_plays_there_when_an_address_is_set(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("nas_android_runtime", ROOT / "android-server/app/src/main/python/android_server_runtime.py")
    runtime = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runtime)
    monkeypatch.setitem(sys.modules, "java", SimpleNamespace(jclass=lambda _name: SimpleNamespace(SERVER_DATA_SHA256="", SERVER_DATA_BYTES=0)))
    monkeypatch.setattr(runtime, "_copy_asset", lambda *_given: None)
    monkeypatch.setattr(runtime, "install_bundle", lambda *_given: tmp_path)
    monkeypatch.setattr(runtime, "_install_bundled_translations", lambda *_given: {"state": "absent"})
    made = []

    class Remote:
        def __init__(self, *given):
            made.append(given[:3])

        def status(self):
            return {"running": True, "remote": {"address": "nas"}}

    monkeypatch.setattr(relay, "Remote", Remote)
    log = SimpleNamespace(log=lambda _line: None)
    status = json.loads(runtime.start(str(tmp_path), None, log, remote_address="nas", remote_password="pw"))
    assert status["running"] and made == [(tmp_path, "nas", "pw")] and json.loads(runtime.status_json())["remote"] == {"address": "nas"}
    service = (ROOT / "android-server/app/src/main/java/game/qualiarts/idolypride/localserver/ServerService.java").read_text()
    assert ": null, remoteAddress, remotePassword);" in service


def test_the_image_has_what_the_server_needs():
    text = (ROOT / "docker/Dockerfile").read_text()
    lock = {row["name"]: row["version"] for row in tomllib.loads((ROOT / "uv.lock").read_text())["package"]}
    pins = dict(re.findall(r"([a-z0-9-]+)==([0-9.]+)", text))
    assert pins and all(lock[name] == version for name, version in pins.items())
    for line in re.findall(r"^COPY (?!--from)(.*)$", text, re.M):
        assert all((ROOT / name).exists() for name in line.split()[:-1]), line
    compose = (ROOT / "docker/docker-compose.yml").read_text()
    assert f'"{relay.PORT}:{relay.PORT}"' in compose and f"EXPOSE {relay.PORT}" in text
    page = (ROOT / "docker/nas.js").read_text()
    words = re.findall(r"(\w+): \"", page.split("const WORDS", 1)[1].split("};", 1)[0])
    assert len(words) == 3 * len(set(words))
