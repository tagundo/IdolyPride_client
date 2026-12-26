// SPDX-License-Identifier: AGPL-3.0-or-later
#pragma once
// The camera of a 360 LIVE for the MP4 export: what its owner has set when the
// MV is queued, and the same again in the scene that the export opens. The MV's
// own camera work is one of its five kinds and needs neither place nor turn.
// tools/audit_mp4_panorama.py checks the offsets and entries on both platforms.
#include "mp4_queue.hpp"
namespace idoly_mp4_panorama {
using Method=const void;
using Camera=idoly_mp4_queue::PanoramaCamera;
struct Vector3 {float x=0,y=0,z=0;};
struct Offsets {
    size_t control_player=0x30;
    size_t control_camera=0x60;
    size_t control_transition=0x80;
    size_t control_initialized=0xa8;
    size_t player_switcher=0x90;
    size_t camera_switches=0x18;
    size_t camera_index=0x28;
    size_t camera_target=0x2c;
    size_t dolly_places=0x98;
    size_t dolly_rail=0xa0;
    size_t rail_offset=0x68;
};
inline constexpr const char*control_type="Solis.Photography.Photography360LiveControlPresenter";
inline constexpr const char*player_type="Solis.Common.Photography.Photography360Live3DPresenter";
inline constexpr const char*transition_type="Solis.OutGame.PanoramaPhotographyLiveScreenTransitionData";
enum Kind : int32_t {stage=1,dolly=2,idol=3,drone=4,original=5};
struct Api {
    bool(*is_type)(void*,const char*)=nullptr;
    bool(*exact_type)(void*,const char*)=nullptr;
    bool(*alive)(void*)=nullptr;
    size_t(*array_length)(void*)=nullptr;
    void*(*array_data)(void*)=nullptr;
    void*(*transform)(void*,Method*)=nullptr;
    Vector3(*angles)(void*,Method*)=nullptr;
    void(*set_angles)(void*,Vector3,Method*)=nullptr;
    void(*position)(void*,Vector3*,Method*)=nullptr;
    void(*set_position)(void*,Vector3*,Method*)=nullptr;
    void(*set_mode)(void*,int32_t,Method*)=nullptr;
    void(*set_target)(void*,int32_t,Method*)=nullptr;
    void(*set_camera)(void*,void*,int32_t,Method*)=nullptr;
    void(*gyro_off)(void*,Method*)=nullptr;
    void(*dolly_place)(void*,float,Method*)=nullptr;
    bool complete()const{return is_type&&exact_type&&alive&&array_length&&array_data&&transform&&angles&&set_angles
        &&position&&set_position&&set_mode&&set_target&&set_camera&&gyro_off&&dolly_place;}
};
template<class T>inline T field(void*object,size_t offset){T value{};memcpy(&value,static_cast<uint8_t*>(object)+offset,sizeof value);return value;}
template<class T>inline void put(void*object,size_t offset,T value){memcpy(static_cast<uint8_t*>(object)+offset,&value,sizeof value);}
// The scene's parts in use. switched is the virtual camera; the MV's own camera work has none.
struct View {void*camera=nullptr,*switched=nullptr,*transform=nullptr,*rail=nullptr;float*place=nullptr;int32_t kind=0;};
inline bool ready(const Api&api,void*control,const Offsets&o={}){
    return api.complete()&&control&&api.is_type(control,control_type)&&api.alive(control)&&field<uint8_t>(control,o.control_initialized)==1;
}
inline int32_t kind_of(const Api&api,void*camera){
    static constexpr const char*names[]={nullptr,"Solis.Photography.Photography360LiveStageCamera","Solis.Photography.Photography360LiveDollyCamera",
        "Solis.Photography.Photography360LiveOshiCamera","Solis.Photography.Photography360LiveDroneCamera","Solis.Photography.Photography360LiveAutoCamera"};
    for(int32_t kind=1;kind<=5;++kind)if(api.exact_type(camera,names[kind]))return kind;
    return 0;
}
inline const char*view(const Api&api,void*control,View&out,const Offsets&o={}){
    out=View{};
    if(!ready(api,control,o))return "panorama_scene_not_ready";
    void*camera=field<void*>(control,o.control_camera);
    const int32_t kind=camera?kind_of(api,camera):0;
    if(!kind)return "panorama_camera_unknown";
    out.camera=camera;out.kind=kind;
    if(kind==original)return nullptr;
    void*switches=field<void*>(camera,o.camera_switches);
    const int32_t index=field<int32_t>(camera,o.camera_index);
    if(!switches||index<0||index>63||static_cast<size_t>(index)>=api.array_length(switches))return "panorama_camera_index_invalid";
    out.switched=static_cast<void**>(api.array_data(switches))[index];
    if(!out.switched||!api.is_type(out.switched,"Solis.Common.Live.SwitchPanoramaLiveCamera")||!api.alive(out.switched))return "panorama_camera_missing";
    out.transform=api.transform(out.switched,nullptr);
    if(!out.transform||!api.alive(out.transform))return "panorama_camera_missing";
    if(kind!=dolly)return nullptr;
    void*places=field<void*>(camera,o.dolly_places);
    if(!places||static_cast<size_t>(index)>=api.array_length(places))return "panorama_dolly_invalid";
    out.place=static_cast<float*>(api.array_data(places))+index;
    void*rail=field<void*>(camera,o.dolly_rail);
    if(rail&&api.alive(rail))out.rail=rail;
    return nullptr;
}
inline const char*read(const Api&api,void*control,Camera&out,const Offsets&o={}){
    View now;if(const char*error=view(api,control,now,o))return error;
    Camera result{};result.type=now.kind;
    if(now.kind!=original){
        result.index=field<int32_t>(now.camera,o.camera_index);result.target=field<int32_t>(now.camera,o.camera_target);
        if(now.kind==idol)result.target=-1; // The camera itself belongs to an idol.
        const Vector3 turn=api.angles(now.transform,nullptr);
        result.rotation[0]=turn.x;result.rotation[1]=turn.y;result.rotation[2]=turn.z;
        if(now.kind==drone){Vector3 at{};api.position(now.transform,&at,nullptr);result.place[0]=at.x;result.place[1]=at.y;result.place[2]=at.z;}
        if(now.kind==dolly){result.place[0]=*now.place;if(now.rail)result.place[1]=field<float>(now.rail,o.rail_offset+4);}
    }
    if(!idoly_mp4_queue::detail::panorama_camera(result))return "panorama_camera_values_invalid";
    out=result;return nullptr;
}
// Uses the calls of the original's own buttons, so its lists and its focus follow.
// The scene must have the cast of the queued MV.
inline const char*apply(const Api&api,void*control,const Camera&wanted,const Offsets&o={}){
    if(!idoly_mp4_queue::detail::panorama_camera(wanted))return "panorama_camera_values_invalid";
    if(!ready(api,control,o))return "panorama_scene_not_ready";
    // The export must not follow the movements of the phone.
    api.gyro_off(control,nullptr);
    api.set_mode(control,wanted.type,nullptr);
    View now;if(const char*error=view(api,control,now,o))return error;
    if(now.kind!=wanted.type)return "panorama_camera_kind_differs";
    if(now.kind==original)return nullptr;
    if(field<int32_t>(now.camera,o.camera_index)!=wanted.index){
        if(static_cast<size_t>(wanted.index)>=api.array_length(field<void*>(now.camera,o.camera_switches)))return "panorama_camera_index_invalid";
        void*player=field<void*>(control,o.control_player);
        if(!player||!api.is_type(player,player_type)||!api.alive(player))return "panorama_scene_not_ready";
        void*switcher=field<void*>(player,o.player_switcher);if(!switcher||!api.alive(switcher))return "panorama_scene_not_ready";
        api.set_camera(now.camera,switcher,wanted.index,nullptr);
    }
    if(now.kind!=idol&&field<int32_t>(now.camera,o.camera_target)!=wanted.target)api.set_target(control,wanted.target,nullptr);
    if(const char*error=view(api,control,now,o))return error;
    if(field<int32_t>(now.camera,o.camera_index)!=wanted.index||(now.kind!=idol&&field<int32_t>(now.camera,o.camera_target)!=wanted.target))
        return "panorama_camera_not_taken";
    api.set_angles(now.transform,Vector3{wanted.rotation[0],wanted.rotation[1],wanted.rotation[2]},nullptr);
    if(now.kind==drone){Vector3 at{wanted.place[0],wanted.place[1],wanted.place[2]};api.set_position(now.transform,&at,nullptr);}
    if(now.kind==dolly){
        *now.place=wanted.place[0];api.dolly_place(now.switched,wanted.place[0],nullptr);
        if(now.rail)put<float>(now.rail,o.rail_offset+4,wanted.place[1]);
    }
    return nullptr;
}
} // namespace idoly_mp4_panorama
