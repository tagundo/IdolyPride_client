"""The native library itself reads whether the crowd of an MV is unwanted.

The Android app packages a fixed Java client that refuses unknown playback
fields, so this choice must not travel with the others.
"""
from pathlib import Path
import re
import shutil
import subprocess

import pytest

from idoly_local.playback import AUDIENCE_ROUTE, PlaybackState

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = (ROOT / "client-presentation/native/bridge.cpp").read_text()


def test_the_choice_follows_the_server_and_survives_missing_answers(tmp_path):
    compiler = shutil.which("g++") or shutil.which("clang++")
    if compiler is None:
        pytest.skip("Host C++ compiler unavailable")
    poll = re.search(r"void poll_audience\(\) \{.*?\n\}\n", BRIDGE, re.S)[0]
    state = re.search(r"std::atomic<bool> audience_unwanted\{false\};\nbool playback_mute_audience\(\).*?\n", BRIDGE)[0]
    path = tmp_path / "client-playback.json"
    server = PlaybackState(path)
    off = server.audience_reply().decode()
    path.write_text('{"schema":1,"revision":1,"wait_for_orientation":true,"mute_audience":true}')
    on = server.audience_reply().decode()
    source = tmp_path / "poll.cpp"
    source.write_text("""#include <atomic>
#include <cassert>
#include <cstddef>
#include <cstdio>
#include <cstring>
const char *answer=nullptr;
bool exchange_http(const char *verb,const char *path,const char *body,char *output,size_t capacity,char *,size_t,size_t) {
    assert(!std::strcmp(verb,"GET")&&!std::strcmp(path,"%s")&&!body);
    if (!answer) return false;
    std::snprintf(output,capacity,"%%s",answer);return true;
}
%s%s
int main() {
    const char *on=R"(%s)",*off=R"(%s)";
    const auto ask=[](const char *text) { answer=text;poll_audience();return playback_mute_audience(); };
    assert(!playback_mute_audience()&&!ask(nullptr)&&!ask(off)&&ask(on));
    assert(ask(nullptr)&&ask("{}")&&ask("")&&ask("{\\"muted\\":1}")); // Kept.
    assert(!ask(off)&&!ask(nullptr));
}
""" % (AUDIENCE_ROUTE, state, poll, on, off))
    binary = tmp_path / "poll"
    subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", str(source), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], check=True)


def test_both_apps_poll_it():
    assert "poll_audience();" in BRIDGE[BRIDGE.index("void *phone_poll("):][:400]
    assert "poll_audience();" in (ROOT / "client-presentation/ios/transport.hpp").read_text()


def test_the_packaged_client_still_gets_exactly_its_three_fields(tmp_path):
    java = (ROOT / "client-presentation/java/game/qualiarts/idolypride/presentation/PresentationClient.java").read_text()
    fields = re.search(r"PLAYBACK_KEYS = keys\(([^)]*)\)", java)[1].replace('"', "").split(", ")
    path = tmp_path / "client-playback.json"
    path.write_text('{"schema":1,"revision":1,"wait_for_orientation":true,"mute_audience":true}')
    assert set(PlaybackState(path).client_settings()) == set(fields) == {"schema", "revision", "wait_for_orientation"}
