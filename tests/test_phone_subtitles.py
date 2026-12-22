"""Call subtitles from the prepared text pack to the game client."""
import http.client
import threading

import pytest

from idoly_local.assets import create_asset_server
from idoly_local.phone_subtitles import PhoneSubtitles, encode

CLIPS = {"sud_vo_phone_tel-b": [{"milliseconds": 500, "text": "다른 통화"}],
         "sud_vo_phone_tel-a": [{"milliseconds": 0, "text": "{user} 씨!"}, {"milliseconds": 1500, "text": "둘째\n줄\n"}]}


def test_document_is_stable_sorted_and_keeps_every_line():
    revision, document = encode(CLIPS)
    assert document.decode() == (f"IDOLY-PHONE-SUBTITLES 1 {revision} 2 3\n"
        "@sud_vo_phone_tel-a\n0 {user} 씨!\n1500 둘째\v줄\n@sud_vo_phone_tel-b\n500 다른 통화\n")
    assert encode(dict(reversed(CLIPS.items()))) == (revision, document)
    changed = {**CLIPS, "sud_vo_phone_tel-b": [{"milliseconds": 501, "text": "다른 통화"}]}
    assert encode(changed)[0] != revision


@pytest.mark.parametrize("clips", [
    [], {"Bad": CLIPS["sud_vo_phone_tel-b"]}, {"a\n": CLIPS["sud_vo_phone_tel-b"]}, {"a": []}, {"a": {}},
    {"a": [{"milliseconds": 0}]}, {"a": [{"milliseconds": 0, "text": "x", "more": 1}]},
    {"a": [{"milliseconds": True, "text": "x"}]}, {"a": [{"milliseconds": -1, "text": "x"}]},
    {"a": [{"milliseconds": 86_400_001, "text": "x"}]}, {"a": [{"milliseconds": 0, "text": ""}]},
    {"a": [{"milliseconds": 0, "text": "\n"}]}, {"a": [{"milliseconds": 0, "text": "x\ty"}]},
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
