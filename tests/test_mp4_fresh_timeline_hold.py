"""The fresh export never stops a timeline once its first tick was granted.

A user saw a wrist ribbon hang still in an exported MV. The hold made every
timeline Manual between ticks. Unity stops a graph that becomes Manual, and
playing it again pauses and restarts the child timelines of a Control track;
the child that holds the actors was then set to its time on every tick, its
actor track took that for a seek and called ResetModel, and no ribbon, skirt
or hair could swing. The owned clock already gives a held loop a delta of
zero, so the timelines run on. Only the actors' own graphs still stop, because
ActorSwing steps 1/60 s in every evaluation. These checks run the shipping
functions over a model of Unity's graph states; they do not execute Unity.
"""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "client-presentation/native/bridge.cpp"


def _function(source, signature):
    begin = source.index(signature)
    at = source.index("{", begin) + 1
    depth = 1
    while depth:
        depth += (source[at] == "{") - (source[at] == "}")
        at += 1
    return source[begin:at]


HARNESS = r'''
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <string>
enum class Mp4FreshResult{ok,waiting,stale,unsupported,failed,invalid};
struct Method;
// Unity: Manual (3) stops a playing graph, and no other mode starts it again.
struct Graph{int mode=1;bool playing=true;unsigned stops=0,plays=0;};
struct Director{Graph graph;int mode=1;double time=0;};
namespace mp4actor{struct Method;struct Handle{uint64_t handle=0,version=0;};}
namespace mp4game{struct PlayableGraph{uint64_t handle=0,version=0;};}
Graph*graph_of(uint64_t h){return reinterpret_cast<Graph*>(h);}
bool mp4_actor_graph_mode(mp4actor::Handle*g,int32_t*mode){if(!g->handle)return false;*mode=graph_of(g->handle)->mode;return true;}
void mp4_actor_graph_set(mp4actor::Handle*g,int32_t mode,void*){auto*x=graph_of(g->handle);if(x->mode==mode)return;x->mode=mode;if(mode==3&&x->playing){x->playing=false;++x->stops;}}
bool graph_is_playing(mp4actor::Handle*g,mp4actor::Method*){return graph_of(g->handle)->playing;}
void graph_play(mp4actor::Handle*g,mp4actor::Method*){auto*x=graph_of(g->handle);if(x->playing)return;x->playing=true;if(x->mode!=3)++x->plays;}
struct Rva{uintptr_t rva;};
struct{Rva graph_playing{reinterpret_cast<uintptr_t>(&graph_is_playing)},graph_play{reinterpret_cast<uintptr_t>(&::graph_play)};}mp4_actor_profile;
uintptr_t image_base=0;bool mp4_actor_source_verified=true;
struct Api{
 double(*director_get_time)(void*,Method*)=[](void*d,Method*){return static_cast<Director*>(d)->time;};
 void*(*director_get_asset)(void*,Method*)=[](void*d,Method*)->void*{return d;};
 int32_t(*director_get_mode)(void*,Method*)=[](void*d,Method*){return int32_t(static_cast<Director*>(d)->mode);};
 void(*director_graph_injected)(void*,mp4game::PlayableGraph*,Method*)=[](void*d,mp4game::PlayableGraph*out,Method*){*out={reinterpret_cast<uint64_t>(&static_cast<Director*>(d)->graph),1};};
 bool(*graph_valid)(mp4game::PlayableGraph*,Method*)=[](mp4game::PlayableGraph*g,Method*){return g->handle!=0;};
 struct{int(*director_state)(void*,Method*)=nullptr;}automatic_playback;
}mp4_api;
struct Clock{bool on=true,ticked=false;uint64_t at=0;bool active()const{return on;}bool have_tick()const{return ticked;}uint64_t tick()const{return at;}}the_clock;
namespace idoly_mp4_runtime{Clock&native_clock_scope(){return the_clock;}uint64_t native_entries=0;void diagnostic_event(const char*,const char*,uint64_t=0,uint64_t=0,bool=false){}}
struct Node{bool controlled=false;};struct PathGraph{mp4actor::Handle graph{};int32_t desired_mode=1;};
struct Roster{Node nodes[4];PathGraph path_graphs[1];size_t path_graph_count=0;};
struct Actor{void*animator=nullptr;mp4actor::Handle graph{};};
struct{struct{uint64_t generation=1;void*director=nullptr;}source;Roster*roster=nullptr;Actor actors[1];int32_t actor_modes[1]{1};size_t actor_count=0;
 struct{struct{void*object;}nodes[1];size_t node_count=0;}callbacks;void*directors[4]{};int32_t director_modes[4]{1,1,1,1};mp4actor::Handle director_graphs[4]{};double director_times[4]{};size_t director_count=0;
 bool director_playing[4]{},actor_playing[1]{},path_playing[1]{},playing_traced=false;uint64_t tick=0,prepared_tick=0,brain_serial=0,grant_boundary=0;unsigned render_depth=0;
 bool mono=true,prepared=false,held=false;const char*error="none";}mp4_fresh_host;
struct{uint64_t render_depth=0,callbacks=0;}mp4_fresh_start_gates;int mp4_fresh_stale_at=0;
struct{bool callbacks_unwound(){return true;}bool hold(uint64_t){return true;}bool grant(uint64_t,uint64_t){return true;}}mp4_actor_mono_gate;
bool mp4_fresh_current(void*){return true;}bool mp4_fresh_actors_current(){return true;}
Mp4FreshResult mp4_fresh_fail(Mp4FreshResult r,const char*e){mp4_fresh_host.error=e;return r;}
uint8_t animator_native[0x240],animator[32];
template<class T>bool mp4_actor_field(void*o,size_t at,T&v){std::memcpy(&v,static_cast<uint8_t*>(o)+at,sizeof v);return true;}
bool mp4_fresh_complete_handle(void*){return true;}bool mp4_type_is(void*,const char*){return false;}void mp4_actor_foot_apply_original(void*,void*){}
// ACTUAL
Director master,actors,camera;Graph body,path;Roster roster;
void boundary(){++idoly_mp4_runtime::native_entries;const auto r=mp4_fresh_hold(nullptr);if(r!=Mp4FreshResult::ok){fprintf(stderr,"%s\n",mp4_fresh_host.error);assert(false);}}
// One granted loop: the game advances every timeline that runs, and the actor graph evaluates once.
void step(uint64_t t){auto&h=mp4_fresh_host;boundary();the_clock.ticked=true;the_clock.at=t;h.prepared=true;h.prepared_tick=t;
 const auto r=mp4_fresh_grant(nullptr,t);if(r!=Mp4FreshResult::ok){fprintf(stderr,"%s\n",h.error);assert(false);}
 assert(body.playing&&body.mode==1);for(auto*d:{&master,&actors,&camera})if(d->graph.playing&&d->graph.mode==1)d->time=double(t)/60;}
int main(int argc,char**argv){assert(argc==2);const std::string mode=argv[1];auto&h=mp4_fresh_host;
 uintptr_t native=reinterpret_cast<uintptr_t>(animator_native);std::memcpy(animator+16,&native,8);
 h.roster=&roster;h.source.director=&master;h.directors[0]=&master;h.directors[1]=&actors;h.directors[2]=&camera;h.director_count=3;roster.nodes[1].controlled=roster.nodes[2].controlled=true;
 roster.path_graphs[0].graph={reinterpret_cast<uint64_t>(&path),1};roster.path_graph_count=1;
 h.actors[0]={animator,{reinterpret_cast<uint64_t>(&body),1}};h.actor_count=1;
 if(mode=="path_child"){camera.mode=camera.graph.mode=3;camera.graph.playing=false;h.director_modes[2]=3;}
 // Before the first tick everything stands still, as the original clocks still ran.
 boundary();boundary();
 for(auto*g:{&master.graph,&actors.graph,&body,&path})assert(!g->playing&&g->mode==3&&g->stops==1);
 step(0);
 for(auto*g:{&master.graph,&actors.graph,&path})assert(g->playing&&g->mode==1&&g->plays==1);
 if(mode=="game_pauses"){camera.graph.playing=false;}
 for(uint64_t t=1;t<=20;++t){
  // Every third tick waits for a picture; nothing may move meanwhile.
  if(t%3==0)for(int i=0;i<4;++i){const double at=master.time;boundary();assert(!body.playing&&body.mode==3);assert(master.time==at&&actors.time==at&&actors.graph.playing);}
  if(mode=="child_placed"&&t==9){boundary();actors.time+=1;boundary();actors.time-=1;}
  if(mode=="root_ran"&&t==9){boundary();master.time+=1./60;++idoly_mp4_runtime::native_entries;assert(mp4_fresh_hold(nullptr)==Mp4FreshResult::stale&&!std::strcmp(h.error,"fresh_owned_director_advanced_while_held"));return 0;}
  step(t);assert(master.time==double(t)/60&&actors.time==master.time);
 }
 // One stop and one start in the whole export: no Pause/Play, no seek, no ResetModel.
 for(auto*g:{&master.graph,&actors.graph,&path})assert(g->stops==1&&g->plays==1);
 assert(body.stops>=21&&body.plays==21); // The swinging bones took exactly one step per tick.
 if(mode=="game_pauses")assert(!camera.graph.playing&&camera.graph.plays==1);
 if(mode=="path_child")assert(camera.graph.mode==3&&!camera.graph.plays);
 return 0;}
'''


@pytest.fixture(scope="module")
def hold_binary(tmp_path_factory):
    compiler = shutil.which("g++") or shutil.which("clang++")
    if not compiler:
        pytest.skip("A host C++ compiler is required")
    source = BRIDGE.read_text(encoding="utf-8")
    actual = "\n".join(_function(source, name) for name in (
        "bool mp4_fresh_graph_playing(mp4actor::Handle graph){",
        "bool mp4_fresh_graph_replay(mp4actor::Handle graph,bool was_playing){",
        "Mp4FreshResult mp4_fresh_hold(void*){",
        "Mp4FreshResult mp4_fresh_grant(void*,uint64_t tick){"))
    directory = tmp_path_factory.mktemp("fresh-timeline-hold")
    path, binary = directory / "hold.cpp", directory / "hold"
    path.write_text(HARNESS.replace("// ACTUAL", actual).replace("#include <string>", "#include <string>\n#include <cstdio>"))
    built = subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-g", "-fsanitize=address,undefined",
                            str(path), "-o", str(binary)], capture_output=True, text=True, timeout=45)
    assert built.returncode == 0, built.stdout + built.stderr
    return binary


@pytest.mark.parametrize("scenario", ["plain", "game_pauses", "path_child", "child_placed", "root_ran"])
def test_timelines_run_on_while_only_the_actor_graphs_stop(hold_binary, scenario):
    ran = subprocess.run([str(hold_binary), scenario], capture_output=True, text=True, timeout=10)
    assert ran.returncode == 0, ran.stdout + ran.stderr
