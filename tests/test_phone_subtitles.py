"""Call subtitles from the prepared text pack to the game client."""
import http.client
import json
from pathlib import Path
import shutil
import socket
import subprocess
import threading

import pytest

from idoly_local.assets import create_asset_server
from idoly_local.phone_subtitles import MAX_BYTES, PhoneSubtitles, encode
from idoly_local.text_translation_build import compile_catalog

ROOT = Path(__file__).resolve().parents[1]
SOURCE = {"repository": "https://github.com/public/translations", "revision": "a" * 40}
CLIPS = {"sud_vo_phone_tel-b": [{"milliseconds": 500, "text": "다른 통화"}],
         "sud_vo_phone_tel-a": [{"milliseconds": 0, "text": "{user} 씨!"}, {"milliseconds": 1500, "text": "둘째\n줄\n"},
                                {"milliseconds": 3000, "text": ""}, {"milliseconds": 4000, "text": "끝"}]}


def test_document_is_stable_sorted_and_keeps_every_line():
    revision, document = encode(CLIPS)
    assert document.decode() == (f"IDOLY-PHONE-SUBTITLES 1 {revision} 2 5\n"
        "@sud_vo_phone_tel-a\n0 {user} 씨!\n1500 둘째\v줄\n3000 \n4000 끝\n@sud_vo_phone_tel-b\n500 다른 통화\n")
    assert encode(dict(reversed(CLIPS.items()))) == (revision, document)
    changed = {**CLIPS, "sud_vo_phone_tel-b": [{"milliseconds": 501, "text": "다른 통화"}]}
    assert encode(changed)[0] != revision


@pytest.mark.parametrize("clips", [
    [], {"Bad": CLIPS["sud_vo_phone_tel-b"]}, {"a\n": CLIPS["sud_vo_phone_tel-b"]}, {"a": []}, {"a": {}},
    {"a": [{"milliseconds": 0}]}, {"a": [{"milliseconds": 0, "text": "x", "more": 1}]},
    {"a": [{"milliseconds": True, "text": "x"}]}, {"a": [{"milliseconds": -1, "text": "x"}]},
    {"a": [{"milliseconds": 86_400_001, "text": "x"}]}, {"a": [{"milliseconds": 0, "text": None}]},
    {"a": [{"milliseconds": 0, "text": "x\ty"}]},
    {"a": [{"milliseconds": 0, "text": "가" * 342}]}, {"a": [{"milliseconds": 0, "text": "\ud800"}]},
    {"a": [{"milliseconds": 5, "text": "x"}, {"milliseconds": 5, "text": "y"}]},
    {f"a{i}": [{"milliseconds": 0, "text": "x" * 1024}] for i in range(1024)}])
def test_catalog_that_the_client_would_reject_is_never_sent(clips):
    with pytest.raises(ValueError):
        encode(clips)


@pytest.fixture
def server(tmp_path):
    value = create_asset_server("127.0.0.1", 0, tmp_path)
    thread = threading.Thread(target=value.serve_forever, daemon=True)
    thread.start()
    yield value
    value.shutdown()
    value.server_close()
    thread.join()


def ask(server, target, method="GET"):
    connection = http.client.HTTPConnection(*server.server_address[:2], timeout=5)
    try:
        connection.request(method, target)
        reply = connection.getresponse()
        return reply.status, reply.read(), dict(reply.getheaders())
    finally:
        connection.close()


def test_client_downloads_once_per_revision(server):
    assert ask(server, "/client/phone-subtitles")[0] == 404  # Not prepared.
    server.phone_subtitles = subtitles = PhoneSubtitles(CLIPS)
    status, body, headers = ask(server, "/client/phone-subtitles?revision=" + "0" * 16)
    assert status == 200 and body == encode(CLIPS)[1] and headers["Content-Length"] == str(len(body))
    assert headers["Cache-Control"] == "no-store"
    assert ask(server, "/client/phone-subtitles")[1] == body
    status, body, _ = ask(server, "/client/phone-subtitles?revision=" + subtitles.revision)
    assert (status, body) == (200, f"IDOLY-PHONE-SUBTITLES 1 {subtitles.revision} 0 0\n".encode())
    # Another language without data replaces the lines with an empty catalog.
    server.phone_subtitles = empty = PhoneSubtitles()
    assert empty.revision not in (subtitles.revision, "0" * 16)
    assert ask(server, "/client/phone-subtitles?revision=" + subtitles.revision)[1] == encode({})[1]
    for target in ("/client/phone-subtitles?revision=0", "/client/phone-subtitles?revision=" + "G" * 16,
                   "/client/phone-subtitles?revision=" + "0" * 16 + "\\n", "/client/phone-subtitles/",
                   "/client/phone-subtitlesx", "/client/phone%2Dsubtitles", "/client/phone-subtitles?x=1"):
        assert ask(server, target)[0] == 404, target
    assert ask(server, "/client/phone-subtitles", "HEAD")[0] == 404


@pytest.fixture(scope="module")
def transport(tmp_path_factory):
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("A host C++ compiler is unavailable")
    program = tmp_path_factory.mktemp("transport") / "loopback-http"
    bridge = (ROOT / "client-presentation/native/bridge.cpp").read_text()
    start = bridge.index("void poll_phone_subtitles() {")
    (program.parent / "phone_poll.inc").write_text(bridge[start:bridge.index("\n}\n", start) + 3])
    subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined",
                    "-I", str(program.parent), str(ROOT / "client-presentation/native/tests/loopback_http_test.cpp"), "-o", str(program)],
                   check=True, capture_output=True, timeout=60)

    def get(port, target, limit=MAX_BYTES):
        result = subprocess.run([str(program), str(port), target, str(limit)], capture_output=True, timeout=10)
        assert result.returncode in (0, 1), result.stderr
        return result.stdout if result.returncode == 0 else None
    get.program = program
    return get


def test_native_transport_downloads_the_document_from_the_real_server(server, transport):
    port = server.server_address[1]
    assert transport(port, "/client/phone-subtitles?revision=" + "0" * 16) is None
    large = {f"clip-{i:03}": [{"milliseconds": n, "text": "가나다라마바사 ♪"} for n in range(60)] for i in range(300)}
    server.phone_subtitles = subtitles = PhoneSubtitles(large)
    document = encode(large)[1]
    assert len(document) > 400_000
    assert transport(port, "/client/phone-subtitles?revision=" + "0" * 16) == document
    assert transport(port, "/client/phone-subtitles?revision=" + "0" * 16, len(document)) == document
    assert transport(port, "/client/phone-subtitles?revision=" + "0" * 16, len(document) - 1) is None
    assert transport(port, "/client/phone-subtitles?revision=" + subtitles.revision).endswith(b" 0 0\n")


def test_native_client_asks_a_server_without_subtitles_less_and_less_often(tmp_path, transport):
    failed = []
    server = create_asset_server("127.0.0.1", 0, tmp_path,
        http_request_callback=lambda row: failed.append(row) if row["phase"] == "failed" else None)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    client = subprocess.Popen([str(transport.program), str(server.server_address[1])],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def run(ticks):
        client.stdin.write(f"{ticks}\n")
        client.stdin.flush()
        requests, revision = client.stdout.readline().split()
        return int(requests), revision

    try:
        assert run(1800) == (20, "0" * 16)  # One hour. An older server keeps 128 records.
        assert len(failed) == 20
        server.phone_subtitles = subtitles = PhoneSubtitles(CLIPS)
        assert run(118) == (0, "0" * 16)
        assert run(5) == (5, subtitles.revision)  # The first good reply restores every tick.

        class Broken:
            accepts = staticmethod(lambda target: True)
            reply = staticmethod(lambda target: b"broken\n")
        server.phone_subtitles = Broken
        assert run(7) == (3, subtitles.revision)
        server.phone_subtitles = PhoneSubtitles()
        assert run(8) == (1, server.phone_subtitles.revision)
        server.shutdown()
        server.server_close()
        assert run(20) == (20, server.phone_subtitles.revision)  # Nothing answers, so nothing is recorded.
        assert len(failed) == 20
    finally:
        client.stdin.close()
        assert client.wait(timeout=10) == 0
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.mark.parametrize("reply, body", [
    (b"HTTP/1.0 200 OK\r\nContent-Length: 3\r\n\r\nabc", b"abc"),
    (b"HTTP/1.0 200 OK\r\nContent-Length: 4\r\n\r\nabc", None),   # Cut off.
    (b"HTTP/1.0 200 OK\r\nContent-Length: 2\r\n\r\nabc", None),
    (b"HTTP/1.0 200 OK\r\n\r\nabc", None),
    (b"HTTP/1.0 200 OK\r\nContent-Length: 0000003\r\n\r\nabc", b"abc"),
    (b"HTTP/1.0 200 OK\r\nContent-Length: 00000003\r\n\r\nabc", None),
    (b"HTTP/1.0 206 OK\r\nContent-Length: 3\r\n\r\nabc", None),
    (b"HTTP/1.0 200 OK\r\nContent-Length: 3\r\n\r\na\0c", None),
    (b"", None)])
def test_native_transport_refuses_incomplete_replies(transport, reply, body):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        def answer():
            connection, _ = listener.accept()
            with connection:
                connection.recv(4096)
                connection.sendall(reply)
        thread = threading.Thread(target=answer)
        thread.start()
        assert transport(listener.getsockname()[1], "/x") == body
        thread.join()


def test_native_client_reads_back_every_line_of_a_compiled_catalog(tmp_path):
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("A host C++ compiler is unavailable")
    lines = [{"time": i * 1.13, "line": i, "text": f"{{user}} 씨, {i}번째\\n줄 ♪ 𝄞" + " " * (i % 2)} for i in range(200)]
    for i in range(4, 200, 9):
        lines[i]["text"] = ""  # A pause.
    clips = {f"sud_vo_phone_tel-card-{i:03}": lines[:3 * i + 1] for i in range(60)}
    (tmp_path / "phoneSubtitles.json").write_text(json.dumps({**clips, "sud_vo_phone_empty": [
        {"time": 0, "line": 1, "text": ""}]}))
    compile_catalog(tmp_path, tmp_path, language="ko", source=SOURCE)
    pack = json.loads((tmp_path / "text.json").read_text())["phone"]
    assert "sud_vo_phone_empty" not in pack
    assert pack["sud_vo_phone_tel-card-002"][4] == {"milliseconds": 4520, "text": ""}
    (tmp_path / "document").write_bytes(encode(pack)[1])
    program = tmp_path / "phone-subtitles"
    subprocess.run([compiler, "-std=c++17", str(ROOT / "client-presentation/native/tests/phone_subtitles_test.cpp"),
                    "-o", str(program)], check=True, capture_output=True, timeout=60)
    asked = [(clip, line) for clip, values in pack.items() for line in values]
    result = subprocess.run([str(program), str(tmp_path / "document")], check=True, capture_output=True, timeout=30,
        input="".join(f"{clip} {line['milliseconds']}\n" for clip, line in asked).encode())
    assert result.stdout.decode().split("\n")[:-1] == [line["text"].replace("\n", "\v") for _, line in asked]
