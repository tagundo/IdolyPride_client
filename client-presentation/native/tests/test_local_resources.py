"""Scoped local downloads retain the original result-processing flow."""
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

NATIVE = Path(__file__).resolve().parents[1]


def compile_run(tmp_path, source):
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("Host C++ compiler unavailable")
    binary = tmp_path / "local-resources"
    subprocess.run([compiler, "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror",
                    "-I", str(NATIVE), str(source), "-o", str(binary)],
                   check=True, capture_output=True, timeout=20)
    subprocess.run([str(binary)], check=True, capture_output=True, timeout=5)


def test_gateway_object_and_picture_urls_and_remote_or_malformed_urls(tmp_path):
    compile_run(tmp_path, NATIVE / "tests/local_resource_policy_test.cpp")


def test_actual_hook_preserves_original_calls_and_post_http_error_md5_checks(tmp_path):
    bridge = (NATIVE / "bridge.cpp").read_text()
    fragment = bridge.split("// BEGIN_LOCAL_RESOURCE_REACHABILITY_HOOK\n", 1)[1].split(
        "// END_LOCAL_RESOURCE_REACHABILITY_HOOK", 1)[0]
    source = tmp_path / "hook.cpp"
    source.write_text(r'''
#include <atomic>
#include <cassert>
#include <cstddef>
#include <cstring>
#include <stdexcept>
#include <string>
#include "local_resource_policy.hpp"
using namespace idoly::presentation;
using Method=const void;
std::atomic<bool> ready{true};
template<class T>T read(void*object,size_t offset){T value{};std::memcpy(&value,(char*)object+offset,sizeof value);return value;}
''' + fragment + r'''
struct ManagedString {void*klass{};void*monitor{};int32_t length{};uint16_t data[256]{};};
struct Request {void*klass{};void*monitor{};ManagedString*url{};uint64_t untouched=0x123456789abcdef0;};
static_assert(offsetof(Request,url)==0x10&&offsetof(ManagedString,length)==0x10&&offsetof(ManagedString,data)==0x14);
ManagedString text(const char*ascii){ManagedString value;value.length=(int32_t)std::strlen(ascii);for(int i=0;i<value.length;++i)value.data[i]=(unsigned char)ascii[i];return value;}
bool internet=false,throw_original=false;int original_calls=0,errors_classified=0;void*seen_self{};Method*seen_method{};
bool original(void*self,Method*method){++original_calls;seen_self=self;seen_method=method;if(throw_original)throw std::runtime_error("original");if(!internet)++errors_classified;return internet;}
Method*info=(Method*)0x1234;
enum class Result{IoError,Unreachable,NativeError,HashDiffered,Success};
// Captured original HTTP200 callback ordering: IO before CanReach, then
// IsError and CreateSuccess(expectedMd5,actualMd5). The latter's original
// constructor records hash inequality, which later verification still sees.
Result completed_200(Request&request,bool io,bool native_error,const char*expected,const char*actual,bool adapter){
 if(io)return Result::IoError;
 bool reachable=adapter?resource_can_reach_hook(&request,info):original(&request,info);
 if(!reachable)return Result::Unreachable;
 if(native_error)return Result::NativeError;
 if(std::strcmp(expected,actual))return Result::HashDiffered;
 return Result::Success;
}
int main(){
 resource_can_reach_original=original;
 const char*urls[]={
  "http://127.0.0.1:8080/octo/202050/assetbundle/EiDd9n/1768822424265240",
  "http://127.0.0.1:8080/octo/202050/assetbundle/yFD8qT/1768822424267701",
  "http://127.0.0.1:8080/octo/202050/assetbundle/JTAnvR/1768822424398894",
  "http://127.0.0.1:8080/octo/202050/assetbundle/nTGbK7/1768822424602282",
  "http://127.0.0.1:8080/client/photo-images/6f1f7d3a-6a53-4c8e-9a0e-6e8f0a3c2b11_t"};
 for(auto url:urls){auto value=text(url);Request request;request.url=&value;
  for(int attempt=0;attempt<5;++attempt){assert(completed_200(request,false,false,"md5","md5",false)==Result::Unreachable);assert(completed_200(request,false,false,"md5","md5",true)==Result::Success);}
  assert(completed_200(request,true,false,"md5","md5",true)==Result::IoError);
  assert(completed_200(request,false,true,"md5","md5",true)==Result::NativeError);
  assert(completed_200(request,false,false,"md5","different",true)==Result::HashDiffered);
  assert(request.untouched==0x123456789abcdef0&&!internet);
 }
 assert(original_calls==25&&errors_classified==25);
 auto remote=text("https://d2ilil7yh5oi1v.cloudfront.net/a");Request request;request.url=&remote;
 assert(completed_200(request,false,false,"md5","md5",true)==Result::Unreachable);
 assert(seen_self==&request&&seen_method==info);internet=true;
 assert(completed_200(request,false,false,"md5","md5",true)==Result::Success);
 throw_original=true;try{resource_can_reach_hook(&request,info);assert(false);}catch(const std::runtime_error&){}throw_original=false;
 auto local=text(urls[0]);request.url=&local;ready=false;internet=false;
 assert(completed_200(request,false,false,"md5","md5",true)==Result::Unreachable);ready=true;
 request.url=nullptr;assert(!resource_can_reach_hook(&request,info));
 local.length=-1;request.url=&local;assert(!resource_can_reach_hook(&request,info));
 local.length=200;assert(!resource_can_reach_hook(&request,info));
 local=text(urls[0]);assert(!resource_can_reach_hook(&request,nullptr)&&seen_self==&request&&seen_method==nullptr);
 assert(!resource_can_reach_hook(nullptr,info)&&seen_self==nullptr&&seen_method==info);
}
''')
    compile_run(tmp_path, source)


def test_hook_and_fields_are_version_pinned_on_both_platforms():
    profile = json.loads((NATIVE / "profile.json").read_text())
    alias = profile["aliases"]["resource_can_reach"]
    assert alias["rva"] == "0x8149f68" and alias["prefix16"] == "fe57bea9f44f01a934f9009055bd00b0"
    assert alias["mode"] == "HOOK" and alias["is_static"] is False and alias["parameters"] == []
    assert alias["return_type"]["class"] == "System.Boolean"
    assert profile["local_resource_reachability"]["request_url_offset"] == 0x10
    assert profile["local_resource_reachability"]["string_length_offset"] == 0x10
    assert profile["local_resource_reachability"]["string_utf16_offset"] == 0x14
    ios = json.loads((NATIVE.parent / "ios/profile.json").read_text())
    alias = ios["aliases"]["resource_can_reach"]
    assert alias["name"] == "Octo.Network.BaseDownloadRequest`1.CanReach" and alias["rva"] == 0x6454b8c
    assert alias["prefix16"] == "f657bda9f44f01a9fd7b02a9fd830091" and alias["method_flags"] & 0x10 == 0
    assert (alias["parameters"], alias["return_type"]) == ([], "System.Boolean")
    # One body serves every file request, so the hook decides by the URL alone.
    assert alias["generic_source"]["generic_arguments"] == ["System.Object"]
    for name in ("request_url_offset", "string_length_offset", "string_utf16_offset", "maximum_url_units", "origin"):
        assert ios["local_resource_reachability"][name] == profile["local_resource_reachability"][name]
    installer = (NATIVE.parent / "ios/static_install.hpp").read_text()
    assert installer.count("HOOK(resource_can_reach,resource_can_reach_hook,resource_can_reach_original)") == 1
    bridge = (NATIVE / "bridge.cpp").read_text()
    body = bridge.split("// BEGIN_LOCAL_RESOURCE_REACHABILITY_HOOK\n", 1)[1].split("// END_LOCAL_RESOURCE_REACHABILITY_HOOK", 1)[0]
    assert "resource_can_reach_original(self, method)" in body
    assert "game_call" not in body and "image_base" not in body
    assert "HOOK(resource_can_reach,resource_can_reach_hook,resource_can_reach_original)" in bridge
    # The installer pauses after the font hook so fonts can be captured during
    # initial graphics readiness. Only the MV source observers, which must see
    # the first bundle loads, precede it; a new network hook must not.
    hooks = bridge.split("Hook hooks[] = {", 1)[1].split("};", 1)[0]
    order = re.findall(r"\bHOOK\((\w+),", hooks)
    assert order[:17] == [
        "mp4_scene_shader_loaded", "mp4_scene_shader_unloaded", "mp4_scene_shader_bundle_unload", "mp4_scene_shader_load",
        "mp4_shader_memory_sync", "mp4_shader_memory_async", "mp4_shader_file_async", "mp4_shader_bundle_result",
        "mp4_control_create", "mp4_animation_root_factory", "mp4_animation_clips_factory", "mp4_animation_infinite_factory",
        "mp4_animation_clip_factory", "mp4_animation_interval_add", "mp4_source_timeline_factory",
        "font_awake", "resource_can_reach"]
    assert "HOOK(font_awake,font_awake_hook,font_awake_original)" in hooks
