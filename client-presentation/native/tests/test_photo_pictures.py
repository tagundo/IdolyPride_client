"""Photo saving in the game: the shipped hooks against servers, good and bad, and their pins."""
import http.server
import json
from pathlib import Path
import re
import shutil
import socket
import subprocess
import threading
import time

import pytest

NATIVE = Path(__file__).resolve().parents[1]
IOS = NATIVE.parent / "ios"
ID = "6f1f7d3a-6a53-4c8e-9a0e-6e8f0a3c2b11"
JPEG = b"\xff\xd8\xff\xe0" + bytes(range(256)) * 40 + b"\xff\xd9"


def on_time(milliseconds):
    return 1950 <= milliseconds < 2700  # The limit is two seconds, with room for a busy machine.


@pytest.fixture(scope="module")
def program(tmp_path_factory):
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("A host C++ compiler is unavailable")
    folder = tmp_path_factory.mktemp("photo-pictures")
    bridge = (NATIVE / "bridge.cpp").read_text()
    (folder / "photo_hooks.inc").write_text(
        bridge.split("// BEGIN_PHOTO_PICTURE_HOOKS\n", 1)[1].split("// END_PHOTO_PICTURE_HOOKS", 1)[0])
    built = subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-g", "-fsanitize=address,undefined",
                            "-I", str(folder), str(NATIVE / "tests/photo_pictures_test.cpp"), "-o", str(folder / "photos")],
                           capture_output=True, text=True, timeout=60)
    assert built.returncode == 0, built.stderr
    return folder / "photos"


@pytest.fixture
def game(program, tmp_path):
    """Ask the hooks of a running game; the port may point to any server."""
    running = []

    class Game:
        def __init__(self, port):
            self.process = subprocess.Popen([str(program), str(port)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            running.append(self.process)

        def ask(self, *words):
            self.process.stdin.write(" ".join(map(str, words)) + "\n")
            self.process.stdin.flush()
            return self.process.stdout.readline().rstrip("\n")

        def upload(self, name, data):
            path = tmp_path / "picture"
            path.write_bytes(data)
            saved, connections, milliseconds = self.ask("upload", name, path).split()
            return saved == "1", int(connections), int(milliseconds)
    yield Game
    for process in running:
        process.stdin.close()
        assert process.wait(10) == 0  # Also the sanitizers' answer.
        process.stdout.close()


class Contract(http.server.BaseHTTPRequestHandler):
    """The picture route of docs/feature-foundation.md for one account."""

    def log_message(self, *_):
        pass

    def answer(self, status, body=b"{}"):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.server.asked.append(self.path)
        self.answer(200 if self.path == "/client/photo-images" else 404)

    def do_POST(self):
        account = self.server
        root, _, name = self.path.rpartition("/")
        length = int(self.headers["Content-Length"])
        assert (root, self.headers["Content-Type"], self.headers["Host"]) == ("/client/photo-images", "image/jpeg", "127.0.0.1:8080")
        data = self.rfile.read(length)
        account.requests.append((self.path, length))
        identity = name.removesuffix("_t")
        if identity in account.reserved or account.pictures.get(name) == data:
            account.pictures[name] = data
            self.answer(200)
        else:
            self.answer(409 if identity in account.used else 404)


@pytest.fixture
def server():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Contract)
    server.reserved, server.used, server.pictures, server.requests, server.asked = {ID}, set(), {}, [], []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def test_both_pictures_of_a_shot_reach_the_server_byte_for_byte(server, game):
    client = game(server.server_port)
    large = JPEG * 800  # Close to the 8 MiB limit.
    assert 8 * 1024 ** 2 - 200_000 < len(large) < 8 * 1024 ** 2
    assert client.upload(ID, large)[:2] == (True, 1)
    assert client.upload(ID + "_t", JPEG)[:2] == (True, 1)
    assert server.pictures == {ID: large, ID + "_t": JPEG}
    assert server.requests == [(f"/client/photo-images/{ID}", len(large)), (f"/client/photo-images/{ID}_t", len(JPEG))]
    # The address of either file is the one that the same server serves.
    assert client.ask("url", ID) == f"[http://127.0.0.1:8080/client/photo-images/{ID}]"
    assert client.ask("url", ID + "_t") == f"[http://127.0.0.1:8080/client/photo-images/{ID}_t]"


def test_a_repeated_upload_succeeds_and_every_refusal_is_a_failure(server, game):
    client = game(server.server_port)
    assert client.upload(ID, JPEG)[0]
    server.reserved.clear()
    server.used.add(ID)
    assert client.upload(ID, JPEG)[0]
    assert client.upload(ID, JPEG + b"\0")[:2] == (False, 1)
    assert client.upload("other", JPEG)[:2] == (False, 1)
    assert server.pictures == {ID: JPEG}


@pytest.mark.parametrize("name", ["-", "a/b", "..%2f", "?", "a" * 129, "a\\b", "a:b"])
def test_only_a_picture_name_makes_a_request_or_an_address(server, game, name):
    client = game(server.server_port)
    assert client.upload(name, JPEG)[:2] == (False, 0)
    assert client.ask("url", name) == "[]"


def test_names_and_sizes_at_their_limits(server, game, tmp_path):
    client = game(server.server_port)
    server.reserved |= {"a" * 128, "a" * 126, "A9_.~-", "t", "_t"}
    for name in ("a" * 128, "a" * 126 + "_t", "A9_.~-", "t"):
        assert client.upload(name, JPEG)[:2] == (True, 1), name
        assert client.ask("url", name) == f"[http://127.0.0.1:8080/client/photo-images/{name}]"
    server.pictures.clear()
    assert client.upload(ID, b"")[:2] == (False, 0)
    assert client.ask("upload", ID, "-").split()[:2] == ["0", "0"]  # No byte array at all.
    assert client.upload(ID, bytes(8 * 1024 ** 2 + 1))[:2] == (False, 0)
    assert client.upload(ID + "_t", bytes(1024 ** 2 + 1))[:2] == (False, 0)
    assert client.upload(ID, bytes(8 * 1024 ** 2))[:2] == (True, 1)
    assert client.upload(ID + "_t", bytes(1024 ** 2))[:2] == (True, 1)


def test_signals_of_the_collector_do_not_break_an_upload(server, game):
    client = game(server.server_port)
    assert client.ask("signals") == "ok"
    for _ in range(4):
        assert client.upload(ID, JPEG * 300)[0]
    assert server.pictures[ID] == JPEG * 300
    # They also do not shorten the wait for a silent server.
    with socket.create_server(("127.0.0.1", 0)) as silent:
        waiting = game(silent.getsockname()[1])
        waiting.ask("signals")
        saved, connections, milliseconds = waiting.upload(ID, JPEG)
        assert (saved, connections) == (False, 1) and on_time(milliseconds)
        assert waiting.ask("signalled") == "1"


def serve_once(work):
    listener = socket.create_server(("127.0.0.1", 0))

    def run():
        with listener:
            connection, _ = listener.accept()
            with connection:
                work(connection)
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return listener.getsockname()[1], thread


def request_of(connection):
    data = b""
    while b"\r\n\r\n" not in data:
        data += connection.recv(65536)
    header, _, body = data.partition(b"\r\n\r\n")
    length = int(re.search(rb"Content-Length: (\d+)", header)[1])
    while len(body) < length:
        body += connection.recv(65536)
    return body


@pytest.mark.parametrize("reply, saved", [
    (b"HTTP/1.0 200 OK\r\nContent-Length: 2\r\n\r\n{}", True),
    (b"HTTP/1.1 200 OK\r\n\r\n{}", True),
    (b"HTTP/1.1 200 OK\r\n\r\n" + b"x" * 100_000, True),
    (b"HTTP/1.0 201 Created\r\nContent-Length: 2\r\n\r\n{}", False),
    (b"HTTP/1.0 2000\r\n\r\n", False), (b"HTTP/2.0 200 OK\r\n\r\n{}", False),
    (b"HTTP/1.0 200", False), (b"HTTP", False), (b"", False),
    (b"HTTP/1.0 500 Error\r\n\r\nHTTP/1.0 200 OK\r\n", False)])
def test_only_the_status_200_is_a_saved_picture(game, reply, saved):
    def work(connection):
        assert request_of(connection) == JPEG
        for at in range(0, min(len(reply), 40), 7):  # In small pieces.
            connection.sendall(reply[at:min(at + 7, 40)])
            time.sleep(.002)
        connection.sendall(reply[40:])
    port, thread = serve_once(work)
    result = game(port).upload(ID, JPEG)
    thread.join(5)
    assert result[:2] == (saved, 1) and result[2] < 1500


def test_the_game_waits_two_seconds_at_most(game):
    # Nothing listens: the answer comes at once.
    with socket.create_server(("127.0.0.1", 0)) as closed:
        port = closed.getsockname()[1]
    saved, _, milliseconds = game(port).upload(ID, JPEG)
    assert not saved and milliseconds < 500

    def slow_reader(connection):  # Takes the file in drops and never finishes.
        try:
            for _ in range(40):
                connection.recv(4096)
                time.sleep(.1)
        except OSError:
            pass

    def endless(connection):  # Never lets the reader wait.
        try:
            request_of(connection)
            end = time.monotonic() + 5
            while time.monotonic() < end:
                connection.sendall(b"H" * 262144)
        except OSError:
            pass

    def one_late_byte(connection):
        try:
            request_of(connection)
            time.sleep(1.9)
            connection.sendall(b"H")
            time.sleep(2)
        except OSError:
            pass

    def refuses_early(connection):
        connection.recv(1024)
        connection.sendall(b"HTTP/1.0 413 Too Large\r\nContent-Length: 2\r\n\r\n{}")
    for work, picture in ((slow_reader, bytes(8 * 1024 ** 2)), (endless, JPEG), (one_late_byte, JPEG)):
        port, _ = serve_once(work)
        saved, _, milliseconds = game(port).upload(ID, picture)
        assert not saved and on_time(milliseconds), (work.__name__, milliseconds)
    port, _ = serve_once(refuses_early)
    saved, _, milliseconds = game(port).upload(ID, bytes(8 * 1024 ** 2))
    assert not saved and milliseconds < 1500


def test_the_server_learns_once_per_start_that_this_client_saves_photos(server, game):
    client = game(server.server_port)
    assert client.ask("ticks", 50) == "0"  # Not before both hooks are installed.
    assert client.ask("installed") == "ok"
    assert client.ask("ticks", 500) == "1"
    assert server.asked == ["/client/photo-images"]
    server.shutdown()
    server.server_close()
    assert client.ask("ticks", 100) == "0"  # Nobody has noticed yet.
    assert client.ask("lost") == "0"
    assert client.ask("ticks", 5) == "5"
    again = http.server.ThreadingHTTPServer(("127.0.0.1", server.server_port), Contract)
    again.asked = []
    threading.Thread(target=again.serve_forever, daemon=True).start()
    try:
        assert client.ask("ticks", 100) == "1"
        assert again.asked == ["/client/photo-images"]
    finally:
        again.shutdown()
        again.server_close()


def test_an_older_server_is_asked_less_and_less_often(game):
    class Older(Contract):
        def do_GET(self):
            self.answer(404)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Older)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        client = game(server.server_port)
        client.ask("installed")
        assert client.ask("ticks", 1800) == "20"  # One hour.
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("folder", [NATIVE, IOS])
def test_pins_and_layouts_are_the_original_ones(folder):
    profile = json.loads((folder / "profile.json").read_text())
    facts, aliases = profile["photo_pictures"], profile["aliases"]
    owner = "Solis.Common.Photo.PhotoImageFirebase."
    names = {"photo_upload": owner + "UploadTextureAsync", "photo_download_url": owner + "GetDownloadUrlAsync"}
    assert {alias: row["name"] for alias, row in aliases.items() if alias.startswith("photo_")} == names
    types = [[value.get("type") or value["type_name"] for value in aliases[name]["parameters"]] for name in names]
    assert types == [["Solis.Common.Utility.SolisFirebaseType", "System.String", "System.Byte[]", "System.Threading.CancellationToken"],
                     ["Solis.Common.Utility.SolisFirebaseType", "System.String", "System.String"]]
    assert all(aliases[name]["method_flags"] & 0x10 for name in names)  # Static: no object in the first register.
    header, policy = (NATIVE / "photo_pictures.hpp").read_text(), (NATIVE / "local_resource_policy.hpp").read_text()
    assert f'picture_prefix[] = "{facts["origin"]}"' in policy and facts["origin"].endswith(
        re.search(r'route\[\] = "([^"]+)"', header)[1])
    assert facts["original_firebase_calls_forwarded"] is False
    for text, name in (("field<int32_t>(name, 0x%x)", "string_length_offset"), ("(name) + 0x%x)", "string_utf16_offset"),
                       ("field<uint64_t>(bytes, 0x%x)", "array_length_offset"), ("(bytes) + 0x%x,", "array_data_offset")):
        assert text % facts[name] in header
    compiled = (folder / ("profile.hpp" if folder == NATIVE else "ios_profile.hpp")).read_text()
    for alias in names:
        row = aliases[alias]
        rva = row["rva"] if isinstance(row["rva"], str) else hex(row["rva"])
        prefix = ", ".join("0x" + row["prefix16"][i:i + 2] for i in range(0, 32, 2))
        assert f"inline constexpr Entry {alias}{{{json.dumps(row['name'])}, {rva}u, {{{prefix}}}" in compiled
        assert compiled.count(f"    {alias},\n") == 1


def test_the_official_storage_is_never_called():
    bridge, installer = (NATIVE / "bridge.cpp").read_text(), (IOS / "static_install.hpp").read_text()
    for name in ("photo_upload", "photo_download_url"):
        # Declared, and given to the hook table; called nowhere.
        assert len(re.findall(rf"\b{name}_original\b", bridge)) == 2
        assert not re.search(rf"\b{name}_original\(", bridge + installer)
        for text in (bridge, installer):
            assert text.count(f"HOOK({name},{name}_hook,{name}_original)") == 1
    transport = (IOS / "transport.hpp").read_text()
    assert transport.count("poll_photo_pictures();") == 1 and bridge.count("poll_photo_pictures();") == 1
