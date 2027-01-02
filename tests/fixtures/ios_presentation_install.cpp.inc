#include <atomic>
#include <cassert>
#include <cstdint>
#include <cstring>
#include <map>
#include <pthread.h>
#include <string>
#include <utility>
#include <vector>
namespace pin{struct Entry{const char*name;uintptr_t gateway,slot;};
// PIN_ENTRIES
}
void model_forward(void**);
// HOOK_DECLARATIONS
std::string mode,state_code;std::vector<std::string>notes;
alignas(uintptr_t) unsigned char image[8192]{};
uintptr_t image_base=0;
std::atomic<bool>ready{false},mp4_export_observer_install_complete{false},mp4_actor_managed_installed{false},mp4_actor_burst_installed{false},shared_hooks_ready{false};
std::atomic<const char*>mp4_native_clock_error{"modeled_native_source_unavailable"};
bool mp4_source_verified=false,mp4_control_factory_hook_ready=false;
const char*mp4_binding_error="modeled_game_api_source_unavailable";
struct{bool fps=false,quality=false,resolution=false,aa=false,shadow=false,expanded=false;}state;
pthread_mutex_t status_mutex=PTHREAD_MUTEX_INITIALIZER;
std::map<unsigned,bool>module_flags;
namespace idoly_mp4_runtime{void diagnostic_module(unsigned id,bool value,const char*){module_flags[id]=value;}}
pin::Entry*entries[]={
// ENTRY_POINTERS
};
void**originals[]={
// ORIGINAL_POINTERS
};
constexpr size_t extra_count=36,hook_count=sizeof(entries)/sizeof(*entries)-extra_count; // The extras are listed last.
constexpr unsigned extra_label=1,extra_photo=2,extra_download=4,extra_pick=8,extra_guests=16,extra_actor=32,extra_panorama=64,extra_panorama_mp4=128,extra_inlined=256;unsigned extra_failures=0;
std::atomic<bool>photo_hooks_installed{false},same_idol_installed{false},guest_tiles_installed{false};
unsigned expected_failures(){
 if(mode=="label_rejected"||mode=="label_unready"||mode=="label_gateway")return extra_label;
 if(mode=="photo_rejected"||mode=="photo_unready"||mode=="photo_slot")return extra_photo;
 return mode=="download_rejected"?extra_download:mode=="all_extras_rejected"?511:mode.rfind("merged_",0)==0?extra_inlined:mode.rfind("panorama_",0)==0?extra_panorama:mode.rfind("export_",0)==0?extra_panorama_mp4:mode.rfind("actor_",0)==0?extra_actor:mode.rfind("pick_",0)==0?extra_pick|extra_guests|extra_panorama:mode.rfind("guest_",0)==0?extra_guests:0;
}
unsigned publications=0,original_calls=0,verify_calls=0,load_calls_count=0,finished=0;
bool all_originals(){for(size_t i=0;i<hook_count;++i)if(!*originals[i])return false;return true;}
void ordinary_original(){++original_calls;}
void model_forward(void**original){assert(original&&*original);reinterpret_cast<void(*)()>(*original)();}
void model_publish(uintptr_t*slot,uintptr_t replacement,int order){
 assert(order==__ATOMIC_RELEASE&&all_originals()&&!ready.load());
 bool known=false;for(auto*entry:entries)if(slot==reinterpret_cast<uintptr_t*>(image_base+entry->slot))known=true;
 assert(known&&!*slot&&replacement);*slot=replacement;++publications;
 // A real callback may race publication before primary-ready becomes true.
 // The ordinary forwarding branch is modeled; its saved original is genuine
 // fixture code, and all slots must already be assigned before this call.
 const auto before=original_calls;reinterpret_cast<void(*)()>(replacement)();assert(original_calls==before+1);
}
const void*mapped_unity_header(){static int looks=0;return mode=="late_image"&&++looks<=18000?nullptr:image;}
void pause_ms(unsigned){}
bool verify_static_image(const void*header){++verify_calls;assert(header==image);if(mode.find("_rejected")!=std::string::npos)extra_failures=expected_failures();return mode!="primary_image";}
void set_state(const char*value){state_code=value;}
int list_refreshes=0;void prepare_list_refresh(){assert(!ready.load());++list_refreshes;} // Hooks nothing; its own test covers it.
int sway_steps=0;void prepare_sway_step(){assert(!ready.load());++sway_steps;} // Hooks nothing; its own test covers it.
int live_views=0;void prepare_live_view(){assert(!ready.load());++live_views;} // Hooks nothing; its own test covers it.
void mp4_bootstrap_note(const char*stage,const char*code,bool failed=false){notes.push_back(std::string(stage)+":"+code+(failed?":failed":""));}
void mp4_bootstrap_publish_first_failure(){++finished;}
bool mp4_prepare_native_clock(uintptr_t value){assert(value==reinterpret_cast<uintptr_t>(image));return mode!="native_source";}
bool mp4_prepare_fixed_root(){return mode!="fixed_source";}
bool mp4_prepare_animation_root(){return mode!="animation_source";}
void load_calls(){++load_calls_count;mp4_source_verified=mode!="api_source";}
void shared_cache_load_calls(){}
bool mp4_install_native_clock_api(){assert(all_originals());return mode!="clock_install";}
bool mp4_install_fixed_root(){assert(all_originals());return mode!="fixed_install";}
bool mp4_scene_shader_frontends_current(){assert(all_originals()&&publications);return mode!="scene_frontends";}
bool mp4_scene_shader_origin_install(){assert(all_originals()&&publications);return mode!="scene_origin";}
bool mp4_child_native_install_static(const pin::Entry**actual,size_t count){assert(count==7&&actual[0]==&pin::mp4_director_enqueue&&publications==hook_count);return mp4_source_verified&&mode!="native7";}
bool mp4_capture_native_install_static(const pin::Entry&entry){assert(&entry==&pin::mp4_capture_native_publication&&publications==hook_count);return mp4_source_verified&&mode!="capture";}
bool mp4_audio_native_install_static(const pin::Entry&a,const pin::Entry&b){assert(&a==&pin::mp4_audio_canonical_target&&&b==&pin::mp4_audio_source_process_target&&publications==hook_count);return mp4_source_verified&&mode!="audio";}
bool mp4_capture_queue_frontends_bind(const pin::Entry&a,const pin::Entry&b){assert(&a==&pin::mp4_capture_add_target&&&b==&pin::mp4_capture_request_target&&publications==hook_count);return mp4_source_verified&&mode!="queue";}
namespace rotation{bool ready_for_publish(){assert(all_originals());return mode!="helper_rotation";}}
struct Helper{const char*failure;bool ready(){assert(all_originals());return mode!=failure;}};
Helper preview_ui{"helper_preview"},korean_fallback{"helper_fallback"},korean_list_factory{"helper_list"},sound_tracker{"helper_sound"},label_repair{"label_unready"},picture_store{"photo_unready"};
struct Hook{const pin::Entry*entry;void*replacement;void**original;};
#define __atomic_store_n model_publish
// ACTUAL_INSTALL
#undef __atomic_store_n
int main(int argc,char**argv){assert(argc==2);mode=argv[1];
 for(size_t i=0;i<hook_count+extra_count;++i){entries[i]->gateway=reinterpret_cast<uintptr_t>(&ordinary_original)-reinterpret_cast<uintptr_t>(image)-20;entries[i]->slot=(i+1)*sizeof(uintptr_t);}
 if(mode.rfind("gateway_",0)==0||mode.rfind("slot_",0)==0){
  const size_t index=mode.find("first")!=std::string::npos?0:mode.find("middle")!=std::string::npos?hook_count/2:hook_count-1;
  if(mode.rfind("gateway_",0)==0)entries[index]->gateway=0;else entries[index]->slot=0;
 }
 if(mode=="label_gateway")pin::label_layout.gateway=0;
 if(mode=="photo_slot")pin::photo_download_url.slot=0;
 if(mode=="pick_gateway")pin::same_idol_sheet_button.gateway=0;
 if(mode=="export_slot")pin::mp4_panorama_end.slot=0;
 if(mode=="merged_gateway")pin::mp4_inlined_camera_end.gateway=0;
 if(mode=="panorama_slot")pin::panorama_row.slot=0;
 if(mode=="actor_gateway")pin::mp4_actor_solis_late.gateway=0;
 if(mode=="guest_slot")pin::guest_tile_new.slot=0;
 if(mode=="pick_slot")pin::same_idol_live_initialize.slot=0;
 install(nullptr);
 const bool refused=mode=="primary_image"||mode.rfind("helper_",0)==0||mode.rfind("gateway_",0)==0||mode.rfind("slot_",0)==0;
 assert(ready.load()==!refused);
 if(refused){assert(!publications&&!original_calls&&!finished&&!photo_hooks_installed.load()&&!same_idol_installed.load()&&!mp4_export_observer_install_complete.load());
  assert(!state.fps&&!state.quality&&!state.resolution&&!state.aa&&!state.shadow&&!state.expanded);
  assert(!mp4_actor_managed_installed.load()&&!shared_hooks_ready.load());
  if(mode=="primary_image"){assert(!load_calls_count);assert(state_code=="unsupported");}else assert(state_code=="init_failed");return 0;}
 // A broken extra costs only its own set, and everything about the MV export stays the same.
 const unsigned failed=expected_failures();assert(extra_failures==failed);
 const std::pair<pin::Entry*,unsigned>extras[]={{&pin::label_layout,1},{&pin::photo_upload,2},{&pin::photo_download_url,2},{&pin::resource_can_reach,4},
  {&pin::same_idol_live_initialize,8},{&pin::same_idol_tile_click,8},{&pin::same_idol_place_reset,8},{&pin::same_idol_sheet_button,8},{&pin::same_idol_all_reset,8},
  {&pin::same_idol_song,8},{&pin::same_idol_row,8},{&pin::same_idol_replace,8},{&pin::same_idol_change,8},{&pin::same_idol_actor,8},
  {&pin::guest_collection_new,16},{&pin::guest_tile_new,16},{&pin::guest_voice_wait,16},
  {&pin::guest_panorama_list,16},{&pin::guest_panorama_tile,16},{&pin::guest_panorama_voice,16},{&pin::mp4_actor_solis_late,32},
  {&pin::panorama_open,64},{&pin::panorama_click,64},{&pin::panorama_reset,64},{&pin::panorama_reset_all,64},{&pin::panorama_figure,64},{&pin::panorama_row,64},{&pin::panorama_change,64},{&pin::panorama_actor,64},
  {&pin::mp4_panorama_initialize,128},{&pin::mp4_panorama_player_initialize,128},{&pin::mp4_panorama_end,128},{&pin::mp4_panorama_is_end,128},
  {&pin::mp4_inlined_camera_end,256},{&pin::mp4_inlined_panorama_open,256},{&pin::mp4_inlined_live_end,256}};
 size_t published=hook_count;for(auto&row:extras){
  const bool wanted=!(failed&row.second);uintptr_t replacement=0;if(row.first->slot)std::memcpy(&replacement,image+row.first->slot,sizeof replacement);
  assert((replacement!=0)==wanted);published+=wanted;
 }
 assert(list_refreshes==1&&sway_steps==1&&live_views==1);
 assert(photo_hooks_installed.load()==!(failed&2)&&same_idol_installed.load()==!(failed&8)&&guest_tiles_installed.load()==!(failed&16));
 assert(verify_calls==1&&load_calls_count==1&&all_originals()&&publications==published&&original_calls==published&&finished==1);
 assert(mp4_source_verified==(mode!="api_source"));assert(mp4_export_observer_install_complete.load()==(mode=="normal"||mode=="late_image"||failed));
 assert(module_flags.at(13)==(mode=="normal"||mode=="late_image"||failed));assert(state.fps&&state.quality&&state.resolution&&state.aa&&state.shadow&&state.expanded);
 assert(mp4_actor_managed_installed.load()&&mp4_actor_burst_installed.load()&&shared_hooks_ready.load());
 for(size_t i=0;i<hook_count;++i){uintptr_t replacement=0;std::memcpy(&replacement,image+entries[i]->slot,sizeof replacement);const auto before=original_calls;reinterpret_cast<void(*)()>(replacement)();assert(original_calls==before+1);}
 assert(original_calls==hook_count+published&&!notes.empty());
}
