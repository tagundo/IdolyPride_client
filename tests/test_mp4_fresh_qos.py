"""The frame rate of the player during an MP4 export, with Android's setter and with that of iOS.

Unity's iOS player lowers a target above the screen's rate before the setter returns
(``-[UnityAppController callbackFramerateChange:]``). The export asked for 1000 and took any other
answer for a foreign change, so that on an iPhone, an iPad or a Mac it always ended with
``fresh_qos_configuration_unavailable``.
"""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = (ROOT / "client-presentation/native/bridge.cpp").read_text()
NAMESPACE = BRIDGE[BRIDGE.index("namespace idoly_mp4_fresh_qos {"):BRIDGE.index("} // namespace idoly_mp4_fresh_qos") + 1]

HOST = r'''
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#define CHECK(condition) do{if(!(condition)){std::printf("FAIL %d %s\n",__LINE__,#condition);std::exit(1);}}while(0)
''' + NAMESPACE + r'''
using namespace idoly_mp4_fresh_qos;
int manager,fps=60,vsync=0,screen=0,foreign=0,quality=2,fps_sets=0;
bool observe(void*,Observed&o){o={&manager,0x1000,quality,fps,vsync};return true;}
bool set_fps(void*,int32_t v){++fps_sets;fps=screen&&v>screen?screen:v;if(foreign)fps=foreign;return true;}
bool set_vsync(void*,int32_t v){vsync=v;return true;}
int main(int argc,char**argv){
    CHECK(argc==2);const char*mode=argv[1];State s;
    const bool ios=!std::strncmp(mode,"ios",3);
    const Api api{nullptr,observe,set_fps,set_vsync,ios};
    if(!std::strcmp(mode,"android")){
        vsync=1;CHECK(begin(s,api,1000)==Result::ok&&fps==1000&&vsync==0&&s.wanted_fps==1000);
        CHECK(begin(s,api,1000)==Result::ok&&verify(s,api)==Result::ok&&fps_sets==1);
        CHECK(finish(s,api)==Result::ok&&fps==60&&vsync==1&&!s.active);
    }else if(!std::strcmp(mode,"android_foreign")){
        // There another answer than the requested one is somebody else's.
        foreign=60;CHECK(begin(s,api,1000)==Result::superseded&&!s.entered);
    }else if(!std::strcmp(mode,"ios_60")||!std::strcmp(mode,"ios_120")){
        screen=!std::strcmp(mode,"ios_60")?60:120;fps=screen==120?30:60;const int before=fps;vsync=1;
        CHECK(begin(s,api,1000)==Result::ok&&fps==screen&&vsync==0&&s.wanted_fps==screen);
        CHECK(begin(s,api,1000)==Result::ok&&verify(s,api)==Result::ok&&fps_sets==1);
        fps=24;CHECK(verify(s,api)==Result::superseded);fps=screen;
        CHECK(finish(s,api)==Result::ok&&fps==before&&vsync==1&&!s.active);
    }else if(!std::strcmp(mode,"ios_preference")){
        // The player's own preference may lie above the screen too.
        screen=60;CHECK(begin(s,api,1000)==Result::ok);external_fps_target(s,120);
        CHECK(finish(s,api)==Result::ok&&fps==60&&!s.active);
        CHECK(begin(s,api,1000)==Result::ok);external_fps_target(s,30);CHECK(finish(s,api)==Result::ok&&fps==30);
    }else if(!std::strcmp(mode,"ios_foreign")){
        screen=60;CHECK(begin(s,api,1000)==Result::ok);quality=1;
        CHECK(verify(s,api)==Result::superseded);
        fps=-1;quality=2;State other;foreign=-1;CHECK(begin(other,api,1000)==Result::superseded);
    }else return 2;
    std::puts("ok");
}
'''


@pytest.fixture(scope="module")
def host(tmp_path_factory):
    compiler = shutil.which("c++") or shutil.which("clang++")
    if not compiler:
        pytest.skip("C++ compiler required")
    root = tmp_path_factory.mktemp("mp4-fresh-qos")
    source, binary = root / "qos.cpp", root / "qos"
    source.write_text(HOST)
    built = subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", str(source), "-o", str(binary)],
                           capture_output=True, text=True, timeout=30)
    assert built.returncode == 0, built.stderr
    return binary


@pytest.mark.parametrize("mode", ["android", "android_foreign", "ios_60", "ios_120", "ios_preference", "ios_foreign"])
def test_the_player_may_run_as_fast_as_its_screen(host, mode):
    ran = subprocess.run([str(host), mode], capture_output=True, text=True, timeout=10)
    assert ran.returncode == 0 and ran.stdout == "ok\n", ran.stdout + ran.stderr


def test_only_the_apple_bridge_accepts_the_rate_of_the_screen():
    api = BRIDGE[BRIDGE.index("idoly_mp4_fresh_qos::Api mp4_fresh_qos_api(){"):]
    api = api[:api.index("\n}\n")]
    darwin, android = api.split("#else")
    assert "#ifdef IDOLY_DARWIN_BRIDGE" in darwin and "screen_limits_fps=true" in darwin and "screen_limits_fps=false" in android
