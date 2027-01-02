# SPDX-License-Identifier: AGPL-3.0-or-later
"""The server of the apps on a NAS or another computer that is always on.

It runs the same host as the iOS app and shows the same settings page and outfit editor, to a browser that knows the
password. The game data comes from the app file that the person put in the folder; nothing is downloaded for it.
One port serves everything: a connection that begins with ``relay.MARK`` is a game and goes straight to the server
inside, which listens on its own loopback only; any other is a browser. docs/nas-server.md is the guide.
"""
from __future__ import annotations

import base64
from hmac import compare_digest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import socketserver
import sys
import threading
import time
from urllib.parse import quote, urlsplit
import uuid
import zipfile

from Crypto.Cipher import AES

from idoly_local import relay
from idoly_local.ios_host import PortParams, _Host
from idoly_local.live_engine import DeferredLiveEngine
from idoly_local.octo_cache import open_upstream
from idoly_local.public_payload import install_bundled_translations, install_payload

HERE = Path(__file__).resolve().parent
PACKS = {"ServerData.zip": None, "bundledTranslations.zip": "bundledTranslations.json", "startupTranslations.zip": "startupTranslations.json"}
WHERE = re.compile(r"(?:assets|Payload/[^/]+\.app/LocalServer)/([^/]+)\Z")
PAGES = {"index.html": "text/html; charset=utf-8", "app.js": "text/javascript; charset=utf-8", "styles.css": "text/css; charset=utf-8",
         "nas.js": "text/javascript; charset=utf-8", "nas.css": "text/css; charset=utf-8"}
# The page of the apps offers more: what belongs to the game on the same device, and the sign-in to the official service.
LEFT_OUT = ("mp4_", "official_", "launch_", "mods_open", "text_size", "diagnostics_copy", "save_remote")
EXPORT = re.compile(r"IdolyPride-(?:Resources-(?:ios|android)|Account)-[0-9a-f]{32}\.zip\Z")
UPLOAD = re.compile(r"[0-9A-F]{8}(?:-[0-9A-F]{4}){3}-[0-9A-F]{12}\.zip\Z")
PAUSE = 1  # Seconds after a wrong password.
MAX_COMMAND, MAX_UPLOAD = 64 * 1024, 512 * 1024**3


def unpack(folder, bundle, log):
    """Takes the data of the newest app file in the folder, once for each file. Returns its platform."""
    note = bundle / "app.json"
    try:
        known = json.loads(note.read_text("utf-8"))
    except (OSError, ValueError):
        known = None
    apps = sorted((path for path in folder.iterdir() if path.suffix.lower() in (".apk", ".ipa") and path.is_file()), key=lambda path: path.stat().st_mtime)
    if not apps:
        if known is None:
            raise SystemExit(f"{folder}에 앱 파일이 없습니다. 기기에 설치한 것과 같은 버전의 통합 APK나 통합 IPA를 넣고 다시 시작해 주세요.")
        return known["platform"]  # The file may go once its data is here.
    app, platform = apps[-1], "ios" if apps[-1].suffix.lower() == ".ipa" else "android"
    row = {"name": app.name, "bytes": app.stat().st_size, "changed": app.stat().st_mtime_ns, "platform": platform}
    if known == row:
        return platform
    if known is not None and known["platform"] != platform:
        raise SystemExit("이 폴더의 계정은 " + known["platform"] + "용으로 만들었습니다. 다른 기기용 앱 파일은 다른 폴더의 서버에 넣어 주세요.")
    log(f"{app.name}에서 서버 데이터를 꺼냅니다…")
    fresh = bundle.with_name(bundle.name + ".new")
    shutil.rmtree(fresh, ignore_errors=True)
    fresh.mkdir(parents=True)
    with zipfile.ZipFile(app) as archive:
        found = {match[1]: info for info in archive.infolist() if (match := WHERE.match(info.filename)) and match[1] in PACKS}
        if "ServerData.zip" not in found:
            raise SystemExit(f"{app.name}은 통합 APK나 통합 IPA가 아닙니다.")
        for name, info in found.items():
            with archive.open(info) as source, (fresh / name).open("wb") as target:
                shutil.copyfileobj(source, target, 1024 * 1024)
            if PACKS[name]:
                (fresh / PACKS[name]).write_text(json.dumps({"schema": 1, "platform": platform, **identity(fresh / name)}))
    (fresh / note.name).write_text(json.dumps(row), "utf-8")
    shutil.rmtree(bundle, ignore_errors=True)
    fresh.rename(bundle)
    return platform


def identity(path):
    import hashlib
    with path.open("rb") as source:
        return {"sha256": hashlib.file_digest(source, "sha256").hexdigest(), "bytes": path.stat().st_size}


class Bridge:
    """What the iOS app gives its host, from Python's own libraries."""
    open_url = staticmethod(open_upstream)

    @staticmethod
    def aes_cbc(encrypt, key, iv, payload):
        cipher = AES.new(bytes(key), AES.MODE_CBC, bytes(iv))
        return cipher.encrypt(bytes(payload)) if encrypt else cipher.decrypt(bytes(payload))

    @staticmethod
    def post_event(_raw):
        pass  # The page asks for the state by itself.


class Server:
    def __init__(self, folder, password, *, engine=None, pages=None, ports=None, log=print):
        self.folder, self.password, self.log = Path(folder).resolve(), password, log
        self.bundle, self.data, self.resources = (self.folder / name for name in ("bundle", "server", "resources"))
        self.pages, self.ports = Path(pages or HERE.parent / "ios-unified/web"), ports or PortParams()
        self.platform = unpack(self.folder, self.bundle, log)
        self.host = _Host(bridge=Bridge(), platform=self.platform, installer=self._install,
                          translation_installer=lambda *given, **named: install_bundled_translations(*given, **named, platform=self.platform))
        self.host._live_engine = DeferredLiveEngine(Path(engine or HERE / "libidoly_live.so"))

    def _install(self, source, data, log, **_pin):
        known = identity(source)
        return install_payload(source, data, log, expected_sha256=known["sha256"], expected_bytes=known["bytes"])

    def start(self):
        result = self.host.start(self.bundle, self.data, self.resources, ports=self.ports)
        failure = result.get("startup_failure")
        self.log("서버가 준비되었습니다." if result["running"] else f"서버를 시작하지 못했습니다: {failure}. 앱 파일과 이 서버의 버전이 같은지 확인해 주세요.")
        return result

    def restart(self):
        """Applies what waits for the next start. Games in play see an error and ask again."""
        host = self.host
        with host._commands:
            with host._condition:
                runtime = host._runtime
            if runtime is not None:
                runtime.stop()
            with host._condition:
                host._runtime, host._state = None, "idle"
            return self.start()

    def command(self, request):
        """One request of the settings page. Paths of this machine never reach the page, and it cannot send any."""
        action = request.get("action")
        refuse = {"id": request.get("id"), "ok": False, "error": {"code": "nas_unavailable", "message": "NAS의 서버에서는 쓸 수 없는 기능입니다."}}
        if type(action) is not str or action.startswith(LEFT_OUT):
            return refuse
        if action == "nas_restart":
            return {"id": request.get("id"), "ok": True, "result": self.restart()}
        name = request.pop("upload", None)
        if "path" in request or (name is not None) != (action in ("resources_import", "accounts_preview")) or name is not None and not UPLOAD.match(str(name)):
            return refuse
        if name is not None:
            request["path"] = str(self.data / "imports" / name)
        if action in ("resources_export", "accounts_export"):
            self._retire()
        reply = json.loads(self.host.command(json.dumps(request)))
        result = reply.get("result")
        for row in (result, result.get("resource_operation") if isinstance(result, dict) else None):
            if isinstance(row, dict) and "output_path" in row:
                path = row.pop("output_path")
                row["download"] = Path(path).name if path and row.get("ready") is True else None
        if isinstance(result, dict):
            result.pop("paths", None)
            result["platform"] = self.platform
            catalogs = result.get("runtime", {}).get("resource_library", {}).get("catalogs")
            if isinstance(catalogs, dict):  # The page reads the list of the iOS game.
                catalogs["ios"] = catalogs.get(self.platform)
        return reply

    def _retire(self):
        """The ZIP of an earlier export goes when the next one begins."""
        for path in (self.data / "tmp/exports").glob("IdolyPride-*.zip"):
            if EXPORT.match(path.name):
                path.unlink(missing_ok=True)

    def close(self):
        self.host.close()


class Page(BaseHTTPRequestHandler):
    protocol_version, server_version, sys_version = "HTTP/1.1", "idoly", ""
    timeout = 60
    app = property(lambda self: self.server.app)

    def log_message(self, *_given):
        pass

    def _send(self, status, body=b"", kind="application/json; charset=utf-8", **headers):
        self.send_response(status)
        for name, value in {"Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                            "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer", **{k.replace("_", "-"): v for k, v in headers.items()}}.items():
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, value, status=200):
        self._send(status, json.dumps(value, ensure_ascii=False).encode())

    def _allowed(self, change):
        kind, _, given = self.headers.get("Authorization", "").partition(" ")
        try:
            password = base64.b64decode(given).decode("utf-8").partition(":")[2] if kind.lower() == "basic" else ""
        except (ValueError, UnicodeError):
            password = ""
        if not compare_digest(password.encode(), self.app.password.encode()):
            if given:
                time.sleep(PAUSE)
            self.close_connection = True
            self._send(401, "비밀번호가 필요합니다.".encode(), "text/plain; charset=utf-8", WWW_Authenticate='Basic realm="idoly", charset="UTF-8"')
            return False
        if change and self.headers.get("X-Idoly") != "1":  # Another site open in the same browser cannot add this.
            self.close_connection = True
            self._send(403)
            return False
        return True

    def _size(self, most):
        text = self.headers.get("Content-Length", "")
        size = int(text) if re.fullmatch(r"[0-9]{1,15}", text) else -1
        if not 0 < size <= most:
            self.close_connection = True
            self._send(413)
            return None
        return size

    def do_GET(self):
        path = urlsplit(self.path).path
        if path.startswith("/client/mods/"):
            return self._pass()
        if not self._allowed(False):
            return None
        if path.startswith("/download/"):
            return self._download(path[10:])
        name = path[1:] or "index.html"
        if name not in PAGES:
            return self._send(404)
        raw = ((HERE if name.startswith("nas.") else self.app.pages) / name).read_bytes()
        if name == "index.html":
            raw = raw.replace(b"connect-src 'none'", b"connect-src 'self'").replace(
                b'  <script src="app.js" defer></script>', b'  <link rel="stylesheet" href="nas.css">\n  <script src="nas.js" defer></script>\n  <script src="app.js" defer></script>')
        return self._send(200, raw, PAGES[name])

    do_HEAD = do_GET

    def do_POST(self):
        path = urlsplit(self.path).path
        if path.startswith("/client/mods/"):
            return self._pass()
        if not self._allowed(True):
            return None
        if path == "/command":
            size = self._size(MAX_COMMAND)
            if size is None:
                return None
            try:
                request = json.loads(self.rfile.read(size))
                if type(request) is not dict:
                    raise ValueError
            except ValueError:
                return self._send(400)
            return self._json(self.app.command(request))
        if path == "/upload":
            return self._upload()
        return self._send(404)

    do_PUT = do_DELETE = do_POST

    def _upload(self):
        size = self._size(MAX_UPLOAD)
        if size is None:
            return None
        folder = self.app.data / "imports"
        if shutil.disk_usage(folder).free < size + 64 * 1024 * 1024:
            self.close_connection = True
            return self._send(507)
        path = folder / (str(uuid.uuid4()).upper() + ".zip")
        left = size
        try:
            with path.open("xb") as target:
                while left and (block := self.rfile.read(min(left, 1024 * 1024))):
                    target.write(block)
                    left -= len(block)
        finally:
            if left:
                self.close_connection = True
                path.unlink(missing_ok=True)
        return self._send(400) if left else self._json({"upload": path.name})

    def _download(self, name):
        path = self.app.data / "tmp/exports" / name
        if not EXPORT.match(name) or not path.is_file():
            return self._send(404)
        with path.open("rb") as source:
            self.send_response(200)
            for key, value in (("Content-Type", "application/zip"), ("Content-Length", str(os.fstat(source.fileno()).st_size)),
                               ("Content-Disposition", "attachment; filename*=UTF-8''" + quote(name)), ("Cache-Control", "no-store")):
                self.send_header(key, value)
            self.end_headers()
            if self.command != "HEAD":
                shutil.copyfileobj(source, self.wfile, 1024 * 1024)

    def _pass(self):
        """The editor is a page of the server inside, which answers to its own machine only."""
        if not self._allowed(False):
            return None
        size = self.headers.get("Content-Length", "0")
        if self.headers.get("Transfer-Encoding") is not None or not re.fullmatch(r"[0-9]{1,10}", size):
            self.close_connection = True
            return self._send(400)
        inside = HTTPConnection("127.0.0.1", self.app.ports.asset_port, timeout=300)
        try:
            inside.putrequest(self.command, self.path, skip_host=True, skip_accept_encoding=True)
            inside.putheader("Host", f"127.0.0.1:{self.app.ports.asset_port}")
            for name in ("Accept", "Content-Type", "Content-Length", "Range", "If-None-Match", "X-Idoly-Mods"):
                if self.headers.get(name) is not None:
                    inside.putheader(name, self.headers[name])
            inside.endheaders()
            left = int(size)
            while left and (block := self.rfile.read(min(left, 1024 * 1024))):
                inside.send(block)
                left -= len(block)
            answer = inside.getresponse()
            length = answer.getheader("Content-Length")
            self.send_response(answer.status)
            for name, value in answer.getheaders():
                if name.lower() not in ("connection", "keep-alive", "transfer-encoding", "server", "date"):
                    self.send_header(name, value)
            if length is None:
                self.close_connection = True
                self.send_header("Connection", "close")
            self.end_headers()
            shutil.copyfileobj(answer, self.wfile, 1024 * 1024)
        except OSError:
            self.close_connection = True
        finally:
            inside.close()


class Door(socketserver.ThreadingTCPServer):
    """The one port. A game and a browser are told apart by the first bytes they send."""
    allow_reuse_address = daemon_threads = True
    request_queue_size = 64

    def __init__(self, address, app):
        self.app, self._proof = app, relay.proof(app.password).encode()
        super().__init__(address, Page)

    def finish_request(self, request, address):
        request.settimeout(Page.timeout)
        head = request.recv(len(relay.MARK), socket.MSG_PEEK)
        while head and relay.MARK.startswith(head) and len(head) < len(relay.MARK):
            time.sleep(.01)
            head = request.recv(len(relay.MARK), socket.MSG_PEEK)
        if head != relay.MARK:
            return super().finish_request(request, address)
        line = b""
        while not line.endswith(b"\n") and len(line) < 128 and (piece := request.recv(1)):
            line += piece
        words = line.split()
        service = words[1].decode("ascii", "replace") if len(words) == 3 else ""
        if service not in relay.SERVICES or not compare_digest(words[2], self._proof):
            time.sleep(PAUSE)
            return request.sendall(relay.BAD)
        port = self.app.ports.grpc_port if service == "grpc" else self.app.ports.asset_port
        with socket.create_connection(("127.0.0.1", port), timeout=relay.WAIT) as inside:
            request.sendall(relay.GOOD)
            relay.join(request, inside)
        return None

    def handle_error(self, _request, _address):
        if not isinstance(sys.exc_info()[1], (OSError, EOFError)):
            super().handle_error(_request, _address)


def password_for(folder):
    """The chosen password, or one that is made once and kept in the folder."""
    chosen = os.environ.get("IDOLY_PASSWORD", "").strip()
    if chosen:
        return chosen
    path = folder / "password.txt"
    if not path.exists():
        path.write_text("".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(10)) + "\n")
        path.chmod(0o600)
    return path.read_text().strip()


def main():
    folder = Path(os.environ.get("IDOLY_DATA", "/data"))
    folder.mkdir(parents=True, exist_ok=True)
    password = password_for(folder)
    print("비밀번호: " + ("IDOLY_PASSWORD에 정한 것" if os.environ.get("IDOLY_PASSWORD", "").strip() else password), flush=True)
    app = Server(folder, password, log=lambda line: print(line, flush=True))
    door = Door(("0.0.0.0", relay.PORT), app)
    threading.Thread(target=door.serve_forever, name="idoly-door", daemon=True).start()
    app.start()
    print(f"브라우저에서 http://<이 기기의 주소>:{relay.PORT}/ 를 열어 주세요.", flush=True)
    done = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_given: done.set())
    done.wait()
    door.shutdown()
    app.close()


if __name__ == "__main__":
    main()
