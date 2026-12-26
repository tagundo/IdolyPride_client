"""Read and set the camera of a 360 LIVE with the real header and a small model of the original's cameras."""
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = r'''
#include "mp4_panorama.hpp"
#include <cassert>
#include <cstring>
#include <string>
#include <vector>
using namespace idoly_mp4_panorama;
constexpr Offsets offsets{};
struct Object {alignas(8) unsigned char raw[0x100]{};std::string type;bool alive=true;std::vector<void*> items;std::vector<float> numbers;Vector3 angles{},position{};};
template<class T>void set(Object&object,size_t at,T value){std::memcpy(object.raw+at,&value,sizeof value);}
Object&object(void*value){return *static_cast<Object*>(value);}
bool is_type(void*value,const char*type){return value&&object(value).type==type;}
bool alive(void*value){return value&&object(value).alive;}
size_t array_length(void*value){auto&o=object(value);return o.type=="float[]"?o.numbers.size():o.items.size();}
void*array_data(void*value){auto&o=object(value);return o.type=="float[]"?static_cast<void*>(o.numbers.data()):static_cast<void*>(o.items.data());}
// One scene of the original with its five cameras.
struct Scene {
    Object control,player,switcher,cameras[6],switches[6],places,rail;std::vector<Object> virtuals{16},transforms{16};
    int gyro=0,modes=0,targets=0,selections=0,dolly=0;bool refuse=false;
    Scene(){
        static const char*names[]={"","Stage","Dolly","Oshi","Drone","Auto"};
        control.type=control_type;player.type=player_type;switcher.type="switcher";places.type="float[]";places.numbers={0,0};rail.type="rail";
        set(control,offsets.control_player,static_cast<void*>(&player));set(control,offsets.control_initialized,uint8_t(1));
        set(player,offsets.player_switcher,static_cast<void*>(&switcher));
        size_t next=0;for(int kind=1;kind<=5;++kind){
            cameras[kind].type=std::string("Solis.Photography.Photography360Live")+names[kind]+"Camera";set(cameras[kind],offsets.camera_target,int32_t(-1));
            if(kind==5)continue;
            const int count=kind==4?1:kind==3?5:kind==2?2:4;
            for(int i=0;i<count;++i){auto&v=virtuals[next];v.type="Solis.Common.Live.SwitchPanoramaLiveCamera";transforms[next].type="Transform";++next;switches[kind].items.push_back(&v);}
            set(cameras[kind],offsets.camera_switches,static_cast<void*>(&switches[kind]));
        }
        set(cameras[2],offsets.dolly_places,static_cast<void*>(&places));set(cameras[2],offsets.dolly_rail,static_cast<void*>(&rail));
        set(control,offsets.control_camera,static_cast<void*>(&cameras[5]));
    }
    Object&transform(int kind,size_t index){for(size_t i=0;i<virtuals.size();++i)if(&virtuals[i]==switches[kind].items[index])return transforms[i];assert(false);return transforms[0];}
};
Scene*scene=nullptr;
void*transform(void*value,Method*){for(size_t i=0;i<scene->virtuals.size();++i)if(&scene->virtuals[i]==value)return &scene->transforms[i];assert(false);return nullptr;}
Vector3 angles(void*value,Method*){return object(value).angles;}
void set_angles(void*value,Vector3 v,Method*){object(value).angles=v;}
void position(void*value,Vector3*v,Method*){*v=object(value).position;}
void set_position(void*value,Vector3*v,Method*){object(value).position=*v;}
void set_mode(void*control,int32_t kind,Method*){assert(control==&scene->control);++scene->modes;set(scene->control,offsets.control_camera,static_cast<void*>(&scene->cameras[kind]));}
void set_target(void*control,int32_t target,Method*){assert(control==&scene->control);++scene->targets;if(!scene->refuse)set(object(field<void*>(control,offsets.control_camera)),offsets.camera_target,target);}
void set_camera(void*camera,void*switcher,int32_t index,Method*){assert(switcher==&scene->switcher&&camera==field<void*>(&scene->control,offsets.control_camera));++scene->selections;set(object(camera),offsets.camera_index,index);}
void gyro_off(void*control,Method*){assert(control==&scene->control);++scene->gyro;}
void dolly_place(void*value,float place,Method*){assert(object(value).type=="Solis.Common.Live.SwitchPanoramaLiveCamera"&&place==scene->places.numbers[1]);++scene->dolly;}
Api api(){Api a{};a.is_type=is_type;a.exact_type=is_type;a.alive=alive;a.array_length=array_length;a.array_data=array_data;a.transform=transform;a.angles=angles;a.set_angles=set_angles;
    a.position=position;a.set_position=set_position;a.set_mode=set_mode;a.set_target=set_target;a.set_camera=set_camera;a.gyro_off=gyro_off;a.dolly_place=dolly_place;return a;}
bool same(const char*actual,const char*expected){return actual&&expected?!std::strcmp(actual,expected):actual==expected;}
// What its owner sees in one scene is what the export's own scene shows.
void moved(int kind,int32_t index,int32_t target){
    Scene owner,exported;scene=&owner;Api a=api();Object&camera=owner.cameras[kind];
    set(owner.control,offsets.control_camera,static_cast<void*>(&camera));set(camera,offsets.camera_index,index);set(camera,offsets.camera_target,target);
    if(kind!=5){owner.transform(kind,size_t(index)).angles={10,350.5f,1};owner.transform(kind,size_t(index)).position={3,4,5};}
    if(kind==2){owner.places.numbers[size_t(index)]=.75f;set(owner.rail,offsets.rail_offset+4,.5f);}
    Camera seen{};assert(!read(a,&owner.control,seen)&&seen.type==kind&&!owner.gyro&&!owner.modes);
    if(kind==5){assert(seen.index==0&&seen.target==-1);}else assert(seen.index==index&&seen.rotation[1]==350.5f);
    assert(seen.target==(kind==3||kind==5?-1:target)&&(kind==4?seen.place[2]==5:seen.place[2]==0));
    scene=&exported;assert(!apply(a,&exported.control,seen)&&exported.gyro==1);
    assert(field<void*>(&exported.control,offsets.control_camera)==&exported.cameras[kind]);
    if(kind==5)return;
    Object&now=exported.cameras[kind];Object&place=exported.transform(kind,size_t(index));
    assert(field<int32_t>(&now,offsets.camera_index)==index&&place.angles.x==10&&place.angles.y==350.5f&&place.angles.z==1);
    assert(field<int32_t>(&now,offsets.camera_target)==(kind==3?-1:target)&&(kind==4)==(place.position.x==3));
    if(kind==2)assert(exported.places.numbers[1]==.75f&&field<float>(&exported.rail,offsets.rail_offset+4)==.5f&&exported.dolly==1);
    Camera again{};assert(!read(a,&exported.control,again)&&!std::memcmp(&again,&seen,sizeof seen));
}
int main(){
    moved(1,3,2);moved(1,0,-1);moved(2,1,0);moved(3,4,-1);moved(3,2,3);moved(4,0,-1);moved(5,0,-1);
    Scene s;scene=&s;Api a=api();Camera out{};out.type=1;
    set(s.control,offsets.control_initialized,uint8_t(0));assert(same(read(a,&s.control,out),"panorama_scene_not_ready")&&same(apply(a,&s.control,out),"panorama_scene_not_ready")&&!s.modes);
    set(s.control,offsets.control_initialized,uint8_t(1));s.control.alive=false;assert(same(read(a,&s.control,out),"panorama_scene_not_ready"));s.control.alive=true;
    out.index=9;assert(same(apply(a,&s.control,out),"panorama_camera_index_invalid"));
    out.index=1;out.target=1;s.refuse=true;assert(same(apply(a,&s.control,out),"panorama_camera_not_taken"));s.refuse=false;assert(!apply(a,&s.control,out));
    set(s.cameras[1],offsets.camera_index,int32_t(-1));assert(same(read(a,&s.control,out),"panorama_camera_index_invalid"));
    set(s.control,offsets.control_camera,static_cast<void*>(nullptr));assert(same(read(a,&s.control,out),"panorama_camera_unknown"));
    assert(!read(a,&s.control,out)==false&&out.type==1);
    Api partial=a;partial.gyro_off=nullptr;assert(same(read(partial,&s.control,out),"panorama_scene_not_ready"));
    out.type=0;assert(same(apply(a,&s.control,out),"panorama_camera_values_invalid"));
}
'''


def test_the_exported_scene_shows_the_owners_camera(tmp_path):
    compiler = shutil.which("g++") or shutil.which("clang++")
    if not compiler:
        pytest.skip("C++ compiler unavailable")
    source, program = tmp_path / "camera.cpp", tmp_path / "camera"
    source.write_text(SOURCE)
    subprocess.run([compiler, "-std=c++17", "-Wall", "-Wextra", "-Werror", "-I", ROOT / "client-presentation/native",
                    source, "-o", program], check=True, capture_output=True, text=True, timeout=60)
    subprocess.run([program], check=True, timeout=20)


def test_an_export_that_starts_at_once_takes_the_camera_on_the_screen(tmp_path):
    """The selection only has the camera of the menu, whose turn is zero: the stage was behind it."""
    compiler = shutil.which("g++") or shutil.which("clang++")
    if not compiler:
        pytest.skip("C++ compiler unavailable")
    runtime = (ROOT / "client-presentation/native/mp4_queue_runtime.hpp").read_text()
    start = runtime[runtime.index("inline Result fresh_prepare_start(){"):]
    choose = re.search(r"        Result selected=player&&identity\?.*?selected=Result::waiting;\n", start, re.S)[0]
    assert start.index(choose) < start.index("replay.begin(queue_descriptor_work")
    source = tmp_path / "start.cpp"
    source.write_text('''#include <cassert>
enum class Result{ok,waiting};
struct Camera{int type=1;float rotation[3]{};};
struct Descriptor{struct{int source_kind=0;Camera camera;}photo;}queue_descriptor_work;
int kind=2;bool readable=true;
struct{Result selected(void*,Descriptor&d){d={};d.photo.source_kind=kind;return Result::ok;}}selection;
bool read(void*presenter,Camera&camera){assert(presenter);if(readable)camera.rotation[1]=180;return readable;}
bool(*queue_panorama_camera)(void*,Camera&)=read;
Result choose(void*player,void*presenter,bool identity){
''' + choose + '''        return selected;
}
int main(){
    int scene=0;
    assert(choose(&scene,&scene,true)==Result::ok&&queue_descriptor_work.photo.camera.rotation[1]==180);
    readable=false;assert(choose(&scene,&scene,true)==Result::waiting);
    queue_panorama_camera=nullptr;assert(choose(&scene,&scene,true)==Result::waiting);
    kind=1;assert(choose(&scene,&scene,true)==Result::ok&&queue_descriptor_work.photo.camera.rotation[1]==0);
    assert(choose(&scene,&scene,false)==Result::waiting);
}
''')
    binary = tmp_path / "start"
    built = subprocess.run([compiler, "-std=c++17", "-Wall", "-Werror", str(source), "-o", str(binary)], capture_output=True, text=True)
    assert built.returncode == 0, built.stderr
    subprocess.run([str(binary)], check=True)
