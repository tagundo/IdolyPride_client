# SPDX-License-Identifier: AGPL-3.0-or-later
"""Play on the server of another machine, such as a NAS.

The game in both apps knows only its own device: 127.0.0.1:50051 for its requests and 127.0.0.1:8080 for files. So the
app listens there as always and hands each connection on to the one port of ``docker/server.py``. A connection begins
with a line that names the service and proves the password; the other side answers before anything else is sent.
"""
from __future__ import annotations

from collections import deque
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import tempfile
import threading

PORT, FILE = 8090, "client-remote.json"
MARK, GOOD, BAD = b"IDOLY1", b"OK\n", b"NO\n"
SERVICES = ("grpc", "files")
MAX_LINKS, WAIT = 256, 8
_ADDRESS = re.compile(r"(?:http://)?(\[[0-9A-Fa-f:.]{2,45}\]|[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?)(?::([0-9]{1,5}))?/?")


def parse(text):
    """The host and the port of ``192.168.0.10``, ``nas.local:9000`` or ``[fe80::1]:9000``."""
    found = _ADDRESS.fullmatch(text.strip()) if type(text) is str else None
    port = int(found[2] or PORT) if found else 0
    if not 1 <= port <= 65535:
        raise ValueError("remote_address_invalid")
    return found[1].strip("[]"), port


def proof(password):
    return hashlib.sha256(b"idoly-relay\0" + password.encode("utf-8")).hexdigest()


def read(data_dir):
    """The saved address and password, or None when this device uses its own server."""
    path = Path(data_dir) / FILE
    try:
        if path.is_symlink() or path.stat().st_size > 4096:
            return None
        row = json.loads(path.read_text("utf-8"))
        if type(row) is not dict or set(row) != {"schema", "address", "password"} or row["schema"] != 1 or type(row["password"]) is not str:
            return None
        parse(row["address"])
    except (OSError, ValueError):
        return None
    return {"address": row["address"], "password": row["password"]}


def write(data_dir, address, password):
    """Saves where to play from the next start on. An empty address means this device."""
    path = Path(data_dir) / FILE
    if type(address) is not str or type(password) is not str or len(password) > 128:
        raise ValueError("remote_address_invalid")
    if not address.strip():
        path.unlink(missing_ok=True)
        return
    parse(address)
    handle, temporary = tempfile.mkstemp(prefix=".remote-", dir=path.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            json.dump({"schema": 1, "address": address.strip(), "password": password}, out)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _pump(source, target, seen=None):
    try:
        while block := source.recv(256 * 1024):
            target.sendall(block)
            if seen is not None:
                seen()
    except OSError:
        pass
    try:
        target.shutdown(socket.SHUT_WR)
    except OSError:
        pass


def join(one, other, seen=None):
    """Hands on what either side sends until both have finished. ``seen`` hears about each piece from ``one``."""
    for link in (one, other):
        link.settimeout(None)
        try:
            link.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            link.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        except OSError:
            pass
    back = threading.Thread(target=_pump, args=(other, one), name="idoly-relay", daemon=True)
    back.start()
    _pump(one, other, seen)
    back.join()


class Remote:
    """What the apps hold in place of their own server. It keeps no account and no file."""

    def __init__(self, data_dir, address, password, log=None, *, grpc_port=50051, asset_port=8080):
        self._data, self.address, self._target = Path(data_dir), address, parse(address)
        self._proof, self._callback = proof(password).encode(), log
        self._lock, self._logs = threading.Lock(), deque(maxlen=100)
        self._state, self._requests, self._links, self._stopped = "checking", 0, set(), False
        self._listeners, self._threads = {}, {}
        try:
            for service, port in zip(SERVICES, (grpc_port, asset_port)):
                listener = self._listeners[service] = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                listener.bind(("127.0.0.1", port))
                listener.listen(64)
        except OSError:
            self.stop()
            raise
        self._log(f"다른 기기의 서버에 연결합니다: {address}")
        for service in SERVICES:
            self._threads[service] = threading.Thread(target=self._accept, args=(service,), name="idoly-relay-" + service, daemon=True)
            self._threads[service].start()
        threading.Thread(target=self._check, name="idoly-relay-check", daemon=True).start()

    # What ``ios_host`` looks at to see that both listeners are alive.
    @property
    def running(self):
        return not self._stopped and all(thread.is_alive() for thread in self._threads.values())

    _grpc = property(lambda self: self)
    _asset_thread = property(lambda self: self._threads.get("files"))
    _library = None

    def _log(self, line):
        self._logs.append(line)
        if self._callback is not None:
            self._callback(line)

    def _tell(self, state):
        with self._lock:
            changed, self._state = self._state != state, state
        if changed and not self._stopped:
            self._log({"connected": "연결되었습니다.", "refused": "비밀번호가 맞지 않거나 이 앱과 함께 쓸 수 없는 서버입니다.",
                       "unreachable": "서버에 닿지 않습니다. 주소와 그 기기의 서버가 켜져 있는지 확인해 주세요."}[state])

    def _open(self, service):
        link = socket.create_connection(self._target, timeout=WAIT)
        try:
            link.sendall(MARK + b" " + service.encode() + b" " + self._proof + b"\n")
            answer = b""
            while len(answer) < len(GOOD) and (piece := link.recv(len(GOOD) - len(answer))):
                answer += piece
            if answer != GOOD:
                raise PermissionError("relay_refused")
        except BaseException:
            link.close()
            raise
        return link

    def _check(self):
        try:
            self._open("files").close()
        except PermissionError:
            self._tell("refused")
        except OSError:
            self._tell("unreachable")
        else:
            self._tell("connected")

    def _accept(self, service):
        listener = self._listeners[service]
        while not self._stopped:
            try:
                caller, _address = listener.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(caller, service), name="idoly-relay", daemon=True).start()

    def _count(self):
        self._requests += 1

    def _serve(self, caller, service):
        with caller:
            with self._lock:
                if self._stopped or len(self._links) >= 2 * MAX_LINKS:
                    return
                self._links.add(caller)
            link = None
            try:
                link = self._open(service)
                self._tell("connected")
                with self._lock:
                    self._links.add(link)
                join(caller, link, self._count if service == "grpc" else None)
            except PermissionError:
                self._tell("refused")
            except OSError:
                self._tell("unreachable")
            finally:
                with self._lock:
                    self._links -= {caller, link}
                if link is not None:
                    link.close()

    def status(self):
        from .app_runtime import server_settings_status
        ports = {name: listener.getsockname()[1] for name, listener in self._listeners.items()} if self.running else {}
        return {**server_settings_status(self._data), "running": self.running, "profile": "", "last_error": None, "logs": list(self._logs),
                "grpc_address": f"127.0.0.1:{ports.get('grpc', 0)}", "asset_url": f"http://127.0.0.1:{ports.get('files', 0)}",
                "use": {"requests": self._requests, "polls": 0}, "remote": {"address": self.address, "state": self._state}}

    diagnostics_snapshot = status

    def clear_history(self):
        from .app_runtime import clear_server_history
        return clear_server_history(self._data)

    def shared_resources_configuration(self):
        return {"schema": 1, "available": False}

    mp4_configuration = shared_resources_configuration

    def stop(self):
        self._stopped = True
        for listener in self._listeners.values():
            try:
                listener.shutdown(socket.SHUT_RDWR)  # Wakes ``accept`` on Linux; closing does it elsewhere.
            except OSError:
                pass
            listener.close()
        with self._lock:
            links = [link for link in self._links if link is not None]
        for link in links:
            try:
                link.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        for thread in self._threads.values():
            thread.join(2)
