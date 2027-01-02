// All executable patches are made before packaging/signing, never at runtime.
struct DarwinSegment { uintptr_t begin=0, size=0; unsigned protection=0; };
bool within(const DarwinSegment &segment, uintptr_t address, size_t size, unsigned protection) {
    return (segment.protection&protection)==protection && address>=segment.begin
        && size<=segment.size && address-segment.begin<=segment.size-size;
}
bool arm_branch(uintptr_t from, uintptr_t to, uint32_t *instruction) {
    const intptr_t delta=static_cast<intptr_t>(to)-static_cast<intptr_t>(from);
    if ((delta&3) || delta<-(1ll<<27) || delta>=(1ll<<27)) return false;
    *instruction=0x14000000u | (static_cast<uint32_t>(delta/4)&0x3ffffffu); return true;
}
// A function whose failure costs only its own work: the label fix, photo saving,
// offline downloads, one idol in several places or the performers of an MP4
// export, which names this when it is missing. Every other pin still decides
// about the whole library.
constexpr unsigned extra_label=1, extra_photo=2, extra_download=4, extra_pick=8, extra_guests=16, extra_actor=32, extra_panorama=64, extra_panorama_mp4=128, extra_inlined=256;
unsigned extra_failures=0;
unsigned extra_of(const pin::Entry &entry) {
    const uintptr_t at=entry.rva;
    if (at==pin::label_layout.rva || at==pin::label_child_count.rva || at==pin::label_child_at.rva) return extra_label;
    if (at==pin::photo_upload.rva || at==pin::photo_download_url.rva) return extra_photo;
    if (at==pin::same_idol_live_initialize.rva || at==pin::same_idol_tile_click.rva || at==pin::same_idol_place_reset.rva
        || at==pin::same_idol_sheet_button.rva || at==pin::same_idol_all_reset.rva || at==pin::same_idol_set_index.rva
        || at==pin::same_idol_song.rva || at==pin::same_idol_row.rva || at==pin::same_idol_replace.rva
        || at==pin::same_idol_change.rva || at==pin::same_idol_actor.rva) return extra_pick;
    if (at==pin::guest_collection_new.rva || at==pin::guest_tile_new.rva || at==pin::guest_voice_wait.rva
        || at==pin::guest_panorama_list.rva || at==pin::guest_panorama_tile.rva || at==pin::guest_panorama_voice.rva
        || at==pin::guest_user_character.rva) return extra_guests;
    if (at==pin::mp4_actor_solis_late.rva) return extra_actor;
    if (at==pin::panorama_open.rva || at==pin::panorama_click.rva || at==pin::panorama_reset.rva || at==pin::panorama_reset_all.rva
        || at==pin::panorama_figure.rva || at==pin::panorama_row.rva || at==pin::panorama_change.rva
        || at==pin::panorama_actor.rva) return extra_panorama;
    if (at==pin::mp4_panorama_initialize.rva || at==pin::mp4_panorama_player_initialize.rva
        || at==pin::mp4_panorama_end.rva || at==pin::mp4_panorama_is_end.rva) return extra_panorama_mp4;
    if (at==pin::mp4_inlined_camera_end.rva || at==pin::mp4_inlined_panorama_open.rva
        || at==pin::mp4_inlined_live_end.rva) return extra_inlined;
    return at==pin::resource_can_reach.rva?extra_download:0;
}
bool verify_static_image(const void *header) {
    // The packager locks the complete source SHA; this checks UUID, every call
    // site's prefix, branch, gateway and pristine mutable pointer before arming.
    const auto *bytes=static_cast<const unsigned char *>(header);
    if (read<uint32_t>(const_cast<void *>(header),0)!=0xfeedfacf
            || read<uint32_t>(const_cast<void *>(header),4)!=0x0100000c) return false;
    uint32_t count=read<uint32_t>(const_cast<void *>(header),16), size=read<uint32_t>(const_cast<void *>(header),20);
    if (count>128 || size>65536 || size<8) return false;
    DarwinSegment text,data; bool uuid=false;
    struct SectionSpan { uintptr_t begin,end; };
    SectionSpan text_sections[128]{};unsigned text_section_count=0;
    size_t offset=32;
    for (unsigned i=0;i<count;++i) {
        if (offset+8>32+size) return false;
        const uint32_t command=read<uint32_t>(const_cast<unsigned char *>(bytes),offset);
        const uint32_t length=read<uint32_t>(const_cast<unsigned char *>(bytes),offset+4);
        if (length<8 || offset+length>32+size) return false;
        if (command==0x1b && length==24) uuid=!std::memcmp(bytes+offset+8,pin::uuid,16);
        if (command==0x19 && length>=72) {
            const uintptr_t va=read<uint64_t>(const_cast<unsigned char *>(bytes),offset+24);
            const uintptr_t span=read<uint64_t>(const_cast<unsigned char *>(bytes),offset+32);
            const unsigned protection=read<uint32_t>(const_cast<unsigned char *>(bytes),offset+60);
            const uint32_t section_count=read<uint32_t>(const_cast<unsigned char *>(bytes),offset+64);
            if (section_count>128 || section_count>(length-72)/80) return false;
            if (!std::memcmp(bytes+offset+8,"__TEXT\0\0\0\0\0\0\0\0\0\0",16)) {
                if (va!=0 || text.size) return false; text={image_base,span,protection};
                for (unsigned j=0;j<section_count;++j) {
                    const size_t at=offset+72+j*80;
                    const uintptr_t start=read<uint64_t>(const_cast<unsigned char *>(bytes),at+32);
                    const uintptr_t extent=read<uint64_t>(const_cast<unsigned char *>(bytes),at+40);
                    if (start>span || extent>span-start || text_section_count==128) return false;
                    text_sections[text_section_count++]={start,start+extent};
                }
            }
            if (!std::memcmp(bytes+offset+8,"__DATA\0\0\0\0\0\0\0\0\0\0",16)) data={image_base+va,span,protection};
        }
        offset+=length;
    }
    if (!uuid || offset!=32+size) return false;
    auto verified=[&](const pin::Entry &entry) {
        const uintptr_t address=image_base+entry.rva;
        if (!within(text,address,16,5)) return false;
        if (!entry.gateway) {
            if (entry.relay_in || entry.relay_out || std::memcmp(reinterpret_cast<void *>(address),entry.bytes,16)) return false;
            return true;
        }
        uint32_t displaced=0;std::memcpy(&displaced,entry.bytes,4);
        const bool compare_branch=(displaced&0x7e000000u)==0x34000000u;
        const bool relayed=entry.relay_in || entry.relay_out;
        if (relayed) {
            if (!entry.relay_in || entry.relay_out!=entry.relay_in+4 || (entry.relay_in&3)
                    || compare_branch || !within(text,image_base+entry.relay_in,8,5)) return false;
            for (unsigned j=0;j<text_section_count;++j)
                if (entry.relay_in<text_sections[j].end && text_sections[j].begin<entry.relay_out+4) return false;
            for (const auto &other:pin::all)
                if ((entry.relay_in<other.rva+16 && other.rva<entry.relay_out+4)
                        || (other.gateway && entry.relay_in<other.gateway+32 && other.gateway<entry.relay_out+4)) return false;
            uint32_t incoming=0,outgoing=0;
            if (!arm_branch(entry.relay_in,entry.gateway,&incoming)
                    || !arm_branch(entry.relay_out,entry.rva+4,&outgoing)
                    || read<uint32_t>(reinterpret_cast<void *>(image_base+entry.relay_in),0)!=incoming
                    || read<uint32_t>(reinterpret_cast<void *>(image_base+entry.relay_out),0)!=outgoing) return false;
        }
        if (!within(text,image_base+entry.gateway,compare_branch?32:28,5)
                || !within(data,image_base+entry.slot,8,3) || (entry.slot&7)
                || read<uintptr_t>(reinterpret_cast<void *>(image_base+entry.slot),0)) return false;
        uint32_t branch,back;
        if (!arm_branch(entry.rva,relayed?entry.relay_in:entry.gateway,&branch)
                || !arm_branch(entry.gateway+24,relayed?entry.relay_out:entry.rva+4,&back)
                || read<uint32_t>(reinterpret_cast<void *>(address),0)!=branch
                || std::memcmp(reinterpret_cast<void *>(address+4),entry.bytes+4,12)) return false;
        const intptr_t page=static_cast<intptr_t>(entry.slot>>12)-static_cast<intptr_t>(entry.gateway>>12);
        if (page<-(1<<20) || page>=(1<<20)) return false;
        uint32_t words[8]={0x90000010u | ((static_cast<uint32_t>(page)&3)<<29)
            | (((static_cast<uint32_t>(page)>>2)&0x7ffff)<<5),
            0x91000210u | static_cast<uint32_t>((entry.slot&0xfff)<<10),0xc8dffe10u,0xb4000050u,0xd61f0200u,0,back};
        words[5]=displaced;
        if (compare_branch) {
            if ((displaced&31u)==16u || (displaced&31u)==17u) return false;
            int32_t immediate=static_cast<int32_t>((displaced>>5)&0x7ffffu);
            if (immediate&(1<<18)) immediate-=1<<19;
            const intptr_t taken=static_cast<intptr_t>(entry.rva)+static_cast<intptr_t>(immediate)*4;
            if (taken<0 || !arm_branch(entry.gateway+28,static_cast<uintptr_t>(taken),&words[7])) return false;
            words[5]=(displaced&~(0x7ffffu<<5))|(2u<<5);
        }
        if (std::memcmp(reinterpret_cast<void *>(image_base+entry.gateway),words,compare_branch?32:28)) return false;
        return true;
    };
    for (const auto &entry:pin::all) if (!verified(entry)) {
        const unsigned extra=extra_of(entry);
        if (!extra) return false;
        extra_failures|=extra;
    }
    return true;
}
struct Hook { const pin::Entry *entry; void *replacement; void **original; };
// All objects read here are zero/constant-initialized; this path does not
// invoke Unity or make network calls. The constructor may arm a mapped image
// synchronously so startup FontAsset.Awake cannot race the worker scheduler.
const void *mapped_unity_header() {
    constexpr const char suffix[]="/UnityFramework.framework/UnityFramework";
    const void *header=nullptr;
    const unsigned count=_dyld_image_count();
    for (unsigned i=0;i<count;++i) {
        const char *name=_dyld_get_image_name(i);if (!name) continue;
        if (::strstr(name,"/AppKit.framework/")) desktop_host=true;
        const size_t length=std::strlen(name);
        if (length>=sizeof suffix-1 && !std::strcmp(name+length-(sizeof suffix-1),suffix))
            header=_dyld_get_image_header(i);
    }
    return header;
}
void *install(void *) {
    const void *header=nullptr;
    while (!(header=mapped_unity_header())) pause_ms(200); // The settings may stay open for hours before the game starts.
    image_base=reinterpret_cast<uintptr_t>(header);
    if (!verify_static_image(header)) { mp4_bootstrap_note("primary_image","static_image_or_gateway_mismatch",true);set_state("unsupported"); return nullptr; }
    const bool native_source=mp4_prepare_native_clock(image_base);
    const bool fixed_source=native_source&&mp4_prepare_fixed_root();
    const bool animation_source=native_source&&mp4_prepare_animation_root();
    bool offline_complete=native_source&&fixed_source&&animation_source;
    mp4_bootstrap_note("native_clock_source",native_source?"verified":mp4_native_clock_error.load(std::memory_order_acquire),!native_source);
    load_calls();
    mp4_bootstrap_note("game_api_source",mp4_source_verified?"verified":mp4_binding_error,!mp4_source_verified);
    shared_cache_load_calls();
#define HOOK(entry, replacement, original) {&pin::entry,reinterpret_cast<void *>(replacement),reinterpret_cast<void **>(&original)}
    Hook hooks[]={
        HOOK(mp4_scene_shader_loaded,mp4_scene_shader_loaded_hook,mp4_scene_shader_loaded_original),
        HOOK(mp4_scene_shader_unloaded,mp4_scene_shader_unloaded_hook,mp4_scene_shader_unloaded_original),
        HOOK(mp4_scene_shader_bundle_unload,mp4_scene_shader_bundle_unload_hook,mp4_scene_shader_bundle_unload_original),
        HOOK(mp4_scene_shader_load,mp4_scene_shader_load_hook,mp4_scene_shader_load_original),
        HOOK(mp4_shader_memory_sync,mp4_shader_memory_sync_hook,mp4_shader_memory_sync_original),
        HOOK(mp4_shader_memory_async,mp4_shader_memory_async_hook,mp4_shader_memory_async_original),
        HOOK(mp4_shader_file_async,mp4_shader_file_async_hook,mp4_shader_file_async_original),
        HOOK(mp4_shader_bundle_result,mp4_shader_bundle_result_hook,mp4_shader_bundle_result_original),
        HOOK(mp4_control_create,mp4_control_create_hook,mp4_control_create_original),
        HOOK(mp4_animation_root_factory,mp4_animation_root_factory_hook,mp4_animation_root_factory_original),
        HOOK(mp4_animation_clips_factory,mp4_animation_clips_factory_hook,mp4_animation_clips_factory_original),
        HOOK(mp4_animation_infinite_factory,mp4_animation_infinite_factory_hook,mp4_animation_infinite_factory_original),
        HOOK(mp4_animation_clip_factory,mp4_animation_clip_factory_hook,mp4_animation_clip_factory_original),
        HOOK(mp4_animation_interval_add,mp4_animation_interval_add_hook,mp4_animation_interval_add_original),
        HOOK(mp4_source_timeline_factory,mp4_child_factory_hook,mp4_child_factory_original),
        HOOK(mp4_director_enqueue,mp4_director_enqueue_hook,mp4_director_enqueue_original),
        HOOK(mp4_director_append_a,mp4_director_append_a_hook,mp4_director_append_a_original),
        HOOK(mp4_director_append_b,mp4_director_append_b_hook,mp4_director_append_b_original),
        HOOK(mp4_director_collect,mp4_director_collect_hook,mp4_director_collect_original),
        HOOK(mp4_director_deferred_a,mp4_director_deferred_a_hook,mp4_director_deferred_a_original),
        HOOK(mp4_director_deferred_b,mp4_director_deferred_b_hook,mp4_director_deferred_b_original),
        HOOK(mp4_director_graph_create,mp4_child_graph_create_hook,mp4_child_graph_create_original),
        HOOK(mp4_capture_native_publication,mp4_capture_native_hook,mp4_capture_native_original),
        HOOK(mp4_audio_canonical_target,mp4_audio_canonical_hook,mp4_audio_canonical_original),
        HOOK(mp4_audio_source_process_target,mp4_audio_source_process_hook,mp4_audio_source_process_original),
        HOOK(q_set,quality_set_hook,quality_set_original), HOOK(q_apply,quality_apply_hook,quality_apply_original),
        HOOK(q_init,quality_init_hook,quality_init_original), HOOK(q_update,quality_update_hook,quality_update_original),
        HOOK(app_fps_set,app_fps_set_hook,app_fps_set_original),
        HOOK(rt_update,rt_hook,rt_original), HOOK(limited_resolution,limited_hook,limited_original),
        HOOK(scene_main_update,main_update_hook,scene_main_update_original), HOOK(scene_main_reset,main_reset_hook,scene_main_reset_original),
        HOOK(scene_pano_update,pano_update_hook,scene_pano_update_original), HOOK(scene_pano_reset,pano_reset_hook,scene_pano_reset_original),
        HOOK(target_update,target_update_hook,target_update_original), HOOK(target_late,target_late_hook,target_late_original),
        HOOK(fov_get,fov_get_hook,fov_get_original), HOOK(fov_set,fov_set_hook,fov_set_original),
        HOOK(focal_get,focal_get_hook,focal_get_original), HOOK(focal_set,focal_set_hook,focal_set_original),
        HOOK(aa_init,aa_hook,aa_original), HOOK(shadow_update,shadow_hook,shadow_original),
        HOOK(rotation_wait,rotation::wait_hook,rotation::original_wait),
        HOOK(rotation_wait_label,rotation::wait_label_hook,rotation::original_wait_label),
        HOOK(rotation_wait_simple,rotation::wait_simple_hook,rotation::original_wait_simple),
        HOOK(rotation_wait_preview,rotation::wait_preview_hook,rotation::original_wait_preview),
        HOOK(orientation_internal_move,rotation::internal_move_hook,rotation::original_internal_move),
        HOOK(orientation_starts_portrait_ready,rotation::starts_portrait_hook,rotation::original_starts_portrait),
        HOOK(orientation_starts_landscape_ready,rotation::starts_landscape_hook,rotation::original_starts_landscape),
        HOOK(orientation_fixed_portrait_ready,rotation::fixed_portrait_hook,rotation::original_fixed_portrait),
        HOOK(orientation_fixed_landscape_ready,rotation::fixed_landscape_hook,rotation::original_fixed_landscape),
        HOOK(orientation_after_ready,rotation::after_hook,rotation::original_after),
        HOOK(mv_ui_initialize,mv_ui_initialize_hook,mv_ui_initialize_original),
        HOOK(preview_ui_bind,preview_ui_bind_hook,preview_ui_bind_original),
        HOOK(costume_sorted,costume_sorted_hook,costume_sorted_original),
        HOOK(font_awake,font_awake_hook,font_awake_original),
        HOOK(sound_bgm_volume,sound_bgm_volume_hook,sound_bgm_volume_original),
        HOOK(sound_bgm_soundable,sound_bgm_soundable_hook,sound_bgm_soundable_original),
        HOOK(sound_se_volume,sound_se_volume_hook,sound_se_volume_original),
        HOOK(sound_se_soundable,sound_se_soundable_hook,sound_se_soundable_original),
        HOOK(sound_voice_volume,sound_voice_volume_hook,sound_voice_volume_original),
        HOOK(sound_voice_soundable,sound_voice_soundable_hook,sound_voice_soundable_original),
        HOOK(sound_bind,sound_bind_hook,sound_bind_original),
        HOOK(sound_save,sound_save_hook,sound_save_original),
        HOOK(shared_setup,shared_setup_hook,shared_setup_original),
        HOOK(shared_is_cached,shared_is_cached_hook,shared_is_cached_original),
        HOOK(shared_file_path,shared_file_path_hook,shared_file_path_original),
        HOOK(shared_pre_download,shared_pre_download_hook,shared_pre_download_original),
        HOOK(shared_downloader_update,shared_downloader_update_hook,shared_downloader_update_original),
        HOOK(mp4_presenter_update,mp4_presenter_update_hook,mp4_presenter_update_original),
        HOOK(mp4_capture_pass,mp4_capture_pass_hook,mp4_capture_pass_original),
        HOOK(mp4_end_camera,mp4_end_camera_hook,mp4_end_camera_original),
        HOOK(mp4_graph_mode,mp4_graph_mode_hook,mp4_graph_mode_original),
        HOOK(mp4_brain_delta,mp4_brain_delta_hook,mp4_brain_delta_original),
        HOOK(mp4_core_camera,mp4_core_camera_hook,mp4_core_camera_original),
        HOOK(mp4_player_initialize,mp4_player_initialize_hook,mp4_player_initialize_original),
        HOOK(mp4_photography_initialize,mp4_photography_initialize_hook,mp4_photography_initialize_original),
        HOOK(mp4_photography_player_initialize,mp4_photography_player_initialize_hook,mp4_photography_player_initialize_original),
        HOOK(mp4_photography_end,mp4_photography_end_hook,mp4_photography_end_original),
        HOOK(mp4_native_time,mp4_native_time_hook,mp4_native_time_original),
        HOOK(mp4_brain_update,mp4_brain_update_hook,mp4_brain_update_original),
        HOOK(mp4_shader_set,mp4_shader_set_hook,mp4_shader_set_original),
        HOOK(mp4_shader_reset,mp4_shader_reset_hook,mp4_shader_reset_original),
        HOOK(mp4_actor_process,mp4_actor_process_hook,mp4_actor_process_original),
        HOOK(mp4_actor_burst,mp4_actor_burst_hook,mp4_actor_burst_original),
        HOOK(mp4_psyllium_execute,mp4_psyllium_execute_hook,mp4_psyllium_execute_original),
        HOOK(mp4_particle_simulate,mp4_particle_simulate_hook,mp4_particle_simulate_original),
        HOOK(mp4_source_game_object_active,mp4_source_game_object_active_hook,mp4_source_game_object_active_original),
        HOOK(mp4_live_particle_simulate,mp4_live_particle_simulate_hook,mp4_live_particle_simulate_original),
        HOOK(mp4_presenter_end,mp4_presenter_end_hook,mp4_presenter_end_original),
        HOOK(mp4_actor_update,mp4_actor_update_hook,mp4_actor_update_original),
        HOOK(mp4_actor_late,mp4_actor_late_hook,mp4_actor_late_original),
        HOOK(mp4_actor_eye_late,mp4_actor_eye_late_hook,mp4_actor_eye_late_original),
        HOOK(mp4_actor_face_late,mp4_actor_face_late_hook,mp4_actor_face_late_original),
        HOOK(mp4_actor_foot_apply,mp4_actor_foot_apply_hook,mp4_actor_foot_apply_original),
        HOOK(mp4_actor_derived_late_ref,mp4_actor_derived_late_ref_hook,mp4_actor_derived_late_ref_original),
        HOOK(mp4_actor_derived_late_shared,mp4_actor_derived_late_shared_hook,mp4_actor_derived_late_shared_original),
        HOOK(mp4_particle_control_simulate,mp4_particle_control_simulate_hook,mp4_particle_control_simulate_original),
        HOOK(mp4_proflare_start,mp4_proflare_start_hook,mp4_proflare_start_original),
        HOOK(mp4_proflare_enable,mp4_proflare_enable_hook,mp4_proflare_enable_original),
        HOOK(mp4_proflare_disable,mp4_proflare_disable_hook,mp4_proflare_disable_original),
        HOOK(mp4_proflare_try,mp4_proflare_try_hook,mp4_proflare_try_original),
        HOOK(mp4_proflare_initialize,mp4_proflare_initialize_hook,mp4_proflare_initialize_original),
        HOOK(mp4_proflare_batch_late,mp4_proflare_batch_late_hook,mp4_proflare_batch_late_original),
        HOOK(mp4_proflare_batch_disable,mp4_proflare_batch_disable_hook,mp4_proflare_batch_disable_original),
        HOOK(mp4_equipment_late,mp4_equipment_late_hook,mp4_equipment_late_original),
        HOOK(mp4_photography_is_end,mp4_photography_is_end_hook,mp4_photography_is_end_original),
        HOOK(mp4_player_is_end,mp4_player_is_end_hook,mp4_player_is_end_original),
        HOOK(mp4_render_stack,mp4_render_stack_hook,mp4_render_stack_original),
        HOOK(mp4_render_camera,mp4_render_camera_hook,mp4_render_camera_original),
        HOOK(mp4_camera_manual_render,mp4_camera_manual_render_hook,mp4_camera_manual_render_original),
        HOOK(mp4_vlb_draw,mp4_vlb_draw_hook,mp4_vlb_draw_original),
        HOOK(mp4_selected_renderer,mp4_selected_renderer_hook,mp4_selected_renderer_original),
        HOOK(mp4_volume_update,mp4_volume_update_hook,mp4_volume_update_original),
        HOOK(mp4_material_ctor_shader,mp4_material_ctor_shader_hook,mp4_material_ctor_shader_original),
        HOOK(mp4_render_library_ctor,mp4_render_library_ctor_hook,mp4_render_library_ctor_original),
        HOOK(mp4_cine_apply,mp4_cine_apply_hook,mp4_cine_apply_original),
        HOOK(mp4_cine_game_object_ctor,mp4_cine_game_object_ctor_hook,mp4_cine_game_object_ctor_original),
        HOOK(mp4_cine_volume_enable,mp4_cine_volume_enable_hook,mp4_cine_volume_enable_original),
        HOOK(mp4_mirror_late,mp4_mirror_late_hook,mp4_mirror_late_original),
        HOOK(mp4_mirror_parameters,mp4_mirror_parameters_hook,mp4_mirror_parameters_original),
        HOOK(mp4_mirror_destroy,mp4_mirror_destroy_hook,mp4_mirror_destroy_original),
        HOOK(mp4_fog_enable,mp4_fog_enable_hook,mp4_fog_enable_original),
        HOOK(mp4_fog_disable,mp4_fog_disable_hook,mp4_fog_disable_original),
        HOOK(mp4_fog_late,mp4_fog_late_hook,mp4_fog_late_original),
        HOOK(mp4_context_submit,mp4_context_submit_hook,mp4_context_submit_original),
        HOOK(mp4_video_update,mp4_video_update_hook,mp4_video_update_original),
        HOOK(mp4_video_loop,mp4_video_loop_hook,mp4_video_loop_original),
        HOOK(mp4_video_behaviour_play,mp4_video_behaviour_play_hook,mp4_video_behaviour_play_original),
        HOOK(mp4_timeline_play,mp4_timeline_play_hook,mp4_timeline_play_original),
        HOOK(mp4_reset_actor_model,mp4_reset_actor_model_hook,mp4_reset_actor_model_original),
        HOOK(mp4_director_play,mp4_director_play_hook,mp4_director_play_original),
        HOOK(mp4_video_prepared,mp4_video_prepared_hook,mp4_video_prepared_original),
        HOOK(mp4_video_seek,mp4_video_seek_hook,mp4_video_seek_original),
        HOOK(mp4_video_frame_ready,mp4_video_frame_ready_hook,mp4_video_frame_ready_original),
        HOOK(mp4_capture_request,mp4_capture_request_hook,mp4_capture_request_original),
        HOOK(mp4_capture_add_target,mp4_capture_add_hook,mp4_capture_add_original),
        HOOK(mp4_capture_request_target,mp4_capture_target_request_hook,mp4_capture_target_request_original),
        HOOK(mp4_capture_update,mp4_capture_update_hook,mp4_capture_update_original),
        HOOK(mp4_capture_wrapper_ctor,mp4_capture_wrapper_ctor_hook,mp4_capture_wrapper_ctor_original),
        HOOK(mp4_capture_texture_ctor,mp4_capture_texture_ctor_hook,mp4_capture_texture_ctor_original),
        HOOK(mp4_srp_add_precull,mp4_srp_add_precull_hook,mp4_srp_add_precull_original),
        HOOK(mp4_srp_invoke_precull,mp4_srp_invoke_precull_hook,mp4_srp_invoke_precull_original),
        HOOK(mp4_srp_begin_frame,mp4_srp_begin_frame_hook,mp4_srp_begin_frame_original),
        HOOK(mp4_fixed_loop_condition,mp4_fixed_loop_condition_hook,mp4_fixed_loop_condition_original),
        HOOK(phone_talk_step,phone_talk_step_hook,phone_talk_step_original),
        HOOK(phone_view_frame,phone_view_frame_hook,phone_view_frame_original),
        HOOK(phone_view_finish,phone_view_finish_hook,phone_view_finish_original),
    };
    struct { Hook hook; unsigned extra; } extras[]={
        {HOOK(label_layout,label_layout_hook,label_layout_original),extra_label},
        {HOOK(photo_upload,photo_upload_hook,photo_upload_original),extra_photo},
        {HOOK(photo_download_url,photo_download_url_hook,photo_download_url_original),extra_photo},
        {HOOK(resource_can_reach,resource_can_reach_hook,resource_can_reach_original),extra_download},
        {HOOK(same_idol_live_initialize,same_idol_live_hook,same_idol_live_original),extra_pick},
        {HOOK(same_idol_tile_click,same_idol_click_hook,same_idol_click_original),extra_pick},
        {HOOK(same_idol_place_reset,same_idol_reset_hook,same_idol_reset_original),extra_pick},
        {HOOK(same_idol_sheet_button,same_idol_sheet_button_hook,same_idol_sheet_button_original),extra_pick},
        {HOOK(same_idol_all_reset,same_idol_reset_all_hook,same_idol_reset_all_original),extra_pick},
        {HOOK(same_idol_song,same_idol_song_hook,same_idol_song_original),extra_pick},
        {HOOK(same_idol_row,same_idol_row_hook,same_idol_row_original),extra_pick},
        {HOOK(same_idol_replace,same_idol_replace_hook,same_idol_replace_original),extra_pick},
        {HOOK(same_idol_change,same_idol_change_hook,same_idol_change_original),extra_pick},
        {HOOK(same_idol_actor,same_idol_actor_hook,same_idol_actor_original),extra_pick},
        {HOOK(guest_collection_new,guest_collection_hook,guest_collection_original),extra_guests},
        {HOOK(guest_tile_new,guest_tile_hook,guest_tile_original),extra_guests},
        {HOOK(guest_voice_wait,guest_voice_hook,guest_voice_original),extra_guests},
        {HOOK(guest_panorama_list,guest_panorama_list_hook,guest_panorama_list_original),extra_guests},
        {HOOK(guest_panorama_tile,guest_panorama_tile_hook,guest_panorama_tile_original),extra_guests},
        {HOOK(guest_panorama_voice,guest_panorama_voice_hook,guest_panorama_voice_original),extra_guests},
        {HOOK(mp4_actor_solis_late,mp4_actor_solis_late_hook,mp4_actor_solis_late_original),extra_actor},
        {HOOK(panorama_open,panorama_open_hook,panorama_open_original),extra_panorama},
        {HOOK(panorama_click,panorama_click_hook,panorama_click_original),extra_panorama},
        {HOOK(panorama_reset,panorama_reset_hook,panorama_reset_original),extra_panorama},
        {HOOK(panorama_reset_all,panorama_reset_all_hook,panorama_reset_all_original),extra_panorama},
        {HOOK(panorama_figure,panorama_figure_hook,panorama_figure_original),extra_panorama},
        {HOOK(panorama_row,panorama_row_hook,panorama_row_original),extra_panorama},
        {HOOK(panorama_change,panorama_change_hook,panorama_change_original),extra_panorama},
        {HOOK(panorama_actor,panorama_actor_hook,panorama_actor_original),extra_panorama},
        {HOOK(mp4_panorama_initialize,mp4_panorama_initialize_hook,mp4_panorama_initialize_original),extra_panorama_mp4},
        {HOOK(mp4_panorama_player_initialize,mp4_panorama_player_initialize_hook,mp4_panorama_player_initialize_original),extra_panorama_mp4},
        {HOOK(mp4_panorama_end,mp4_panorama_end_hook,mp4_panorama_end_original),extra_panorama_mp4},
        {HOOK(mp4_panorama_is_end,mp4_panorama_is_end_hook,mp4_panorama_is_end_original),extra_panorama_mp4},
        {HOOK(mp4_inlined_camera_end,mp4_inlined_camera_end_hook,mp4_inlined_camera_end_original),extra_inlined},
        {HOOK(mp4_inlined_panorama_open,mp4_inlined_panorama_open_hook,mp4_inlined_panorama_open_original),extra_inlined},
        {HOOK(mp4_inlined_live_end,mp4_inlined_live_end_hook,mp4_inlined_live_end_original),extra_inlined},
    };
#undef HOOK
    for (auto &hook:hooks) {
        if (!hook.entry->gateway || !hook.entry->slot) { set_state("init_failed"); return nullptr; }
        *hook.original=reinterpret_cast<void *>(image_base+hook.entry->gateway+20);
    }
    mp4_control_factory_hook_ready=mp4_control_create_original!=nullptr;
    if (!rotation::ready_for_publish() || !preview_ui.ready() || !korean_fallback.ready() || !korean_list_factory.ready() || !sound_tracker.ready()) { set_state("init_failed"); return nullptr; }
    const bool clock_installed=native_source&&mp4_install_native_clock_api();
    const bool fixed_installed=fixed_source&&mp4_install_fixed_root();
    offline_complete=offline_complete&&clock_installed&&fixed_installed;
    if(!clock_installed)mp4_bootstrap_note("native_clock_install","source_publication_unavailable",true);
    if(!fixed_installed)mp4_bootstrap_note("fixed_root_install","source_publication_unavailable",true);
    // All originals are valid before the first replacement is visible. Any
    // concurrent invocation during publication takes the original path.
    for (auto &hook:hooks) {
        __atomic_store_n(reinterpret_cast<uintptr_t *>(image_base+hook.entry->slot),
            reinterpret_cast<uintptr_t>(hook.replacement),__ATOMIC_RELEASE);
        if(hook.entry==&pin::mp4_scene_shader_load
            &&(!mp4_scene_shader_frontends_current()||!mp4_scene_shader_origin_install())){
            offline_complete=false;mp4_bootstrap_note("scene_origin_observers","source_publication_unavailable",true);
        }
    }
    const pin::Entry*director_native_entries[]={&pin::mp4_director_enqueue,&pin::mp4_director_append_a,
        &pin::mp4_director_append_b,&pin::mp4_director_collect,&pin::mp4_director_deferred_a,
        &pin::mp4_director_deferred_b,&pin::mp4_director_graph_create};
    const bool director_observers=mp4_child_native_install_static(director_native_entries,7);
    const bool capture_observer=mp4_capture_native_install_static(pin::mp4_capture_native_publication);
    const bool audio_observers=mp4_audio_native_install_static(pin::mp4_audio_canonical_target,pin::mp4_audio_source_process_target);
    const bool queue_observers=mp4_capture_queue_frontends_bind(pin::mp4_capture_add_target,pin::mp4_capture_request_target);
    if(!director_observers)mp4_bootstrap_note("director_native_observers","source_publication_unavailable",true);
    if(!capture_observer)mp4_bootstrap_note("capture_native_observer","source_publication_unavailable",true);
    if(!audio_observers)mp4_bootstrap_note("audio_native_observers","source_publication_unavailable",true);
    if(!queue_observers)mp4_bootstrap_note("capture_queue_observers","source_publication_unavailable",true);
    offline_complete=offline_complete&&director_observers&&capture_observer&&audio_observers&&queue_observers;
    mp4_export_observer_install_complete.store(offline_complete,std::memory_order_release);
    mp4_actor_managed_installed.store(true,std::memory_order_release);
    mp4_actor_burst_installed.store(true,std::memory_order_release);
    shared_hooks_ready.store(true,std::memory_order_release);
    pthread_mutex_lock(&status_mutex);
    state.fps=state.quality=state.resolution=state.aa=state.shadow=state.expanded=true;
    pthread_mutex_unlock(&status_mutex);
    if (!label_repair.ready()) extra_failures|=extra_label;
    if (!picture_store.ready()) extra_failures|=extra_photo;
    for (auto &row:extras) if (!row.hook.entry->gateway || !row.hook.entry->slot) extra_failures|=row.extra;
    if (extra_failures&extra_pick) extra_failures|=extra_guests|extra_panorama; // They need the taps and rows of the other set.
    // An empty slot keeps the original function.
    for (auto &row:extras) if (!(extra_failures&row.extra)) {
        *row.hook.original=reinterpret_cast<void *>(image_base+row.hook.entry->gateway+20);
        __atomic_store_n(reinterpret_cast<uintptr_t *>(image_base+row.hook.entry->slot),
            reinterpret_cast<uintptr_t>(row.hook.replacement),__ATOMIC_RELEASE);
    }
    photo_hooks_installed.store(!(extra_failures&extra_photo),std::memory_order_release);
    same_idol_installed.store(!(extra_failures&extra_pick),std::memory_order_release);
    guest_tiles_installed.store(!(extra_failures&extra_guests),std::memory_order_release);
    mp4_bootstrap_note("guest_tiles",extra_failures&extra_guests?"not_installed":"installed");
    prepare_list_refresh();
    prepare_sway_step();
    prepare_live_view();
    mp4_bootstrap_note("panorama_pick",extra_failures&extra_panorama?"not_installed":"installed");
    mp4_bootstrap_note("panorama_mp4",extra_failures&extra_panorama_mp4?"not_installed":"installed");
    mp4_bootstrap_note("inlined_calls",extra_failures&extra_inlined?"not_installed":"installed");
    mp4_bootstrap_note("actor_solis_late",extra_failures&extra_actor?"not_installed":"installed");
    mp4_bootstrap_note("same_idol_pick",extra_failures&extra_pick?"not_installed":"installed");
    ready.store(true,std::memory_order_release);
    mp4_bootstrap_note("primary_presentation","published");
    idoly_mp4_runtime::diagnostic_module(13,offline_complete,"offline_observer_certificates_unavailable");
    idoly_mp4_runtime::diagnostic_module(14,director_observers,"native_director_gateway_unverified");
    idoly_mp4_runtime::diagnostic_module(18,clock_installed,"native_clock_unbound");
    mp4_bootstrap_publish_first_failure();return nullptr;
}
