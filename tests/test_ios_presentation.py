import copy
import hashlib
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tracemalloc

import pytest

from idoly_local import ios_presentation as p

SCENE_APPENDED=('mp4_psyllium_execute','mp4_fixed_loop_condition','mp4_particle_simulate','mp4_live_particle_simulate','mp4_presenter_end','mp4_actor_update','mp4_actor_late','mp4_actor_eye_late','mp4_actor_face_late','mp4_actor_foot_apply','mp4_particle_control_simulate','mp4_actor_derived_late_ref','mp4_actor_derived_late_shared','mp4_equipment_late','mp4_photography_is_end','mp4_player_is_end','mp4_render_stack','mp4_render_camera','mp4_vlb_draw','mp4_selected_renderer','mp4_volume_update','mp4_material_ctor_shader','mp4_render_library_ctor','mp4_cine_apply','mp4_cine_game_object_ctor','mp4_cine_volume_enable','mp4_mirror_late','mp4_mirror_parameters','mp4_mirror_destroy','mp4_fog_enable','mp4_fog_disable','mp4_fog_late','mp4_context_submit','mp4_control_create','mp4_srp_add_precull','mp4_srp_invoke_precull','mp4_srp_begin_frame','mp4_shader_memory_sync','mp4_shader_memory_async','mp4_shader_file_async','mp4_shader_bundle_result','mp4_capture_update','mp4_capture_wrapper_ctor','mp4_capture_texture_ctor','mp4_capture_request','mp4_source_timeline_factory')
SCENE_APPENDED += ('mp4_scene_shader_load','mp4_scene_shader_loaded',
                   'mp4_scene_shader_unloaded','mp4_scene_shader_bundle_unload')
SCENE_APPENDED += ('mp4_source_game_object_active','mp4_animation_root_factory',
                   'mp4_animation_clips_factory','mp4_animation_infinite_factory','mp4_animation_clip_factory',
                   'mp4_capture_add_target','mp4_capture_request_target',
                   'mp4_capture_native_publication','mp4_animation_output_target','mp4_animation_output_create')
SCENE_APPENDED += ('mp4_audio_canonical_target','mp4_audio_source_process_target','mp4_animation_interval_add')

SCENE_APPENDED += ('mp4_director_enqueue', 'mp4_director_append_a', 'mp4_director_append_b', 'mp4_director_collect', 'mp4_director_deferred_a', 'mp4_director_deferred_b', 'mp4_director_graph_create')
SCENE_APPENDED += ('mp4_animation_binding_build','mp4_gobo_late_update','mp4_gobo_disable','mp4_camera_manual_render')
SCENE_APPENDED += ('mp4_proflare_start','mp4_proflare_enable','mp4_proflare_disable',
                   'mp4_proflare_try','mp4_proflare_initialize','mp4_proflare_batch_late','mp4_proflare_batch_disable')
SCENE_APPENDED += ('mp4_monitor_tv_update_texture','mp4_monitor_tv_disable')
SCENE_APPENDED += ('mp4_monitor_image_apply','mp4_monitor_graphic_rebuild')
SCENE_APPENDED += ('mp4_monitor_pool_get','mp4_monitor_pool_release','mp4_monitor_pool_clear')
SCENE_APPENDED += ('mp4_video_prepare_frame','mp4_video_process_frame')
SCENE_APPENDED += ('mp4_video_behaviour_play',)
SCENE_APPENDED += ('mp4_timeline_play',)
SCENE_APPENDED += ('mp4_reset_actor_model',)
SCENE_APPENDED += ('mp4_director_play',)
SCENE_SOURCE_ONLY = set()
SCENE_APPENDED += ('mp4_video_mixer_create', 'mp4_video_playable_create', 'mp4_video_playable_destroy', 'mp4_video_update', 'mp4_video_sync', 'mp4_video_set_skip', 'mp4_video_set_wait_first', 'mp4_video_set_play_on_awake', 'mp4_video_set_loop', 'mp4_video_set_time', 'mp4_video_set_external_reference_time', 'mp4_video_step', 'mp4_video_loop', 'mp4_video_prepared', 'mp4_video_seek', 'mp4_video_error', 'mp4_video_frame_ready', 'mp4_video_image_enable', 'mp4_video_image_late')


def test_animation_interval_add_uses_real_reference_generic_registration_slot():
    """The open declaration and the fully-shared value body are different roles."""
    ios=p.load_profile()['aliases']['mp4_animation_interval_add']
    import json
    android=json.loads((p.PROFILE.parent.parent/'native/profile.json').read_text())['aliases']['mp4_animation_interval_add']
    for row,rva,slot,spec,pointer,generic in (
        (android,'0x686c3ec','0x96002b8',147438,137831,5824),
        (ios,0x4626bbc,0x9b40588,147455,137868,5823),
    ):
        assert row['name']=='UnityEngine.Timeline.IntervalTree`1.Add'
        assert row['rva']==rva and row['registration_pointer_slot_rva']==slot
        assert row['parameter_count']==1 and not row['method_flags']&0x10
        assert row['native_abi']=='void(void*,void*,const MethodInfo*)'
        param=row['parameters'][0]
        assert param['name']=='item' and param.get('type',param.get('type_name'))=='generic-parameter:'+str(generic)
        source=row['generic_source']
        assert source['generic_arguments']==['System.Object']
        assert source['method_spec_index']==spec and source['method_pointer_index']==pointer
        assert int(source['pointer_slot'],16)==int(source['pointer_table'],16)+8*pointer


def test_monitor_pool_hooks_use_actual_shared_reference_generic_slots():
    import json
    android = json.loads((p.PROFILE.parent.parent / 'native/profile.json').read_text())['aliases']
    ios = p.load_profile()['aliases']
    for aliases, rows in (
        (android, (('get', 0x6f04f60, 165887, 196619, 172995),
                   ('release', 0x6f05080, 165889, 196621, 172997),
                   ('clear', 0x6f05164, 165890, 196617, 172993))),
        (ios, (('get', 0x4e7ab14, 166316, 196786, 173184),
               ('release', 0x4e7ac48, 166318, 196788, 173186),
               ('clear', 0x4e7ad40, 166319, 196784, 173182))),
    ):
        for name, rva, method, spec, pointer in rows:
            row = aliases['mp4_monitor_pool_' + name]
            assert row['name'] == 'UnityEngine.Pool.ObjectPool`1.' + name.capitalize()
            assert int(row['rva'], 16) == rva if isinstance(row['rva'], str) else row['rva'] == rva
            assert row['metadata_method_index'] == method and not row['method_flags'] & 0x10
            generic = row['generic_source']
            assert generic['generic_arguments'] == ['System.Object']
            assert generic['method_spec_index'] == spec and generic['method_pointer_index'] == pointer
            assert int(generic['pointer_slot'], 16) == int(generic['pointer_table'], 16) + 8 * pointer
            if name == 'get':
                assert row['parameter_count'] == 0 and row['return_type'].startswith('generic-parameter:')
                assert row['native_abi'] == 'void*(void*,const MethodInfo*)'
            elif name == 'release':
                assert row['parameter_count'] == 1 and row['return_type'] == 'System.Void'
                param = row['parameters'][0]
                assert param.get('type', param.get('type_name')).startswith('generic-parameter:')
                assert row['native_abi'] == 'void(void*,void*,const MethodInfo*)'
            else:
                assert row['parameter_count'] == 0 and row['return_type'] == 'System.Void'


def signed_branch_target(source, instruction):
    assert instruction >> 26 == 0b000101
    value = instruction & 0x3FFFFFF
    if value & (1 << 25):
        value -= 1 << 26
    return source + value * 4


@pytest.mark.parametrize("delta", [-(1 << 27), -4, 0, 4, (1 << 27) - 4])
def test_branch_roundtrips_signed_extremes(delta):
    source = 0x10000000
    assert signed_branch_target(source, p.branch(source, source + delta)) == source + delta


@pytest.mark.parametrize("delta", [-(1 << 27) - 4, (1 << 27), 1, -1])
def test_branch_rejects_range_and_alignment(delta):
    with pytest.raises(ValueError):
        p.branch(0x10000000, 0x10000000 + delta)


def test_gateway_proves_null_fallback_and_original_continuation():
    # LDAR pointer, CBZ skips BR to displaced SUB, then B to original+4.
    code = p.gateway(0x10000, 0x220008, 0x20000, bytes.fromhex("ff0301d1"))
    words = struct.unpack("<7I", code)
    assert words[2:5] == (0xC8DFFE10, 0xB4000050, 0xD61F0200)
    assert 0x10000 + 12 + ((words[3] >> 5) & 0x7FFFF) * 4 == 0x10000 + 20
    assert code[20:24] == bytes.fromhex("ff0301d1")
    assert signed_branch_target(0x10000 + 24, words[6]) == 0x20004


@pytest.mark.parametrize("word", [0x90000000, 0x10000000, 0x58000000, 0x14000000,
                                  0x94000000, 0xD65F03C0, 0xF9400200,
                                  0xB4000010, 0xB5000011])
def test_gateway_rejects_pc_relative_control_flow_and_x16_input(word):
    with pytest.raises(ValueError):
        p.gateway(0x10000, 0x220008, 0x20000, struct.pack("<I", word))


@pytest.mark.parametrize("opcode", [0x34000000, 0x35000000, 0xB4000000, 0xB5000000])
@pytest.mark.parametrize("immediate", [-(1 << 18), -1, 0, 4, (1 << 18) - 1])
def test_compare_branch_gateway_preserves_taken_and_fallthrough_targets(opcode, immediate):
    # The original conditional target is outside CBZ's range from the gateway.
    # A local conditional plus two unconditional branches preserves both paths.
    target, cave = 0x6E9F1E0, 0x97885B0
    word = opcode | ((immediate & 0x7FFFF) << 5) | 3
    code = p.gateway(cave, 0xAB8DA08, target, struct.pack("<I", word))
    words = struct.unpack("<8I", code)
    assert words[2:5] == (0xC8DFFE10, 0xB4000050, 0xD61F0200)
    assert words[5] & ~(0x7FFFF << 5) == word & ~(0x7FFFF << 5)
    assert cave + 20 + ((words[5] >> 5) & 0x7FFFF) * 4 == cave + 28
    assert signed_branch_target(cave + 24, words[6]) == target + 4
    assert signed_branch_target(cave + 28, words[7]) == target + immediate * 4


@pytest.mark.parametrize("item_pointer", [0, 0x10004000])
def test_original_cache_conditional_gateway_executes_both_paths(item_pointer):
    unicorn = pytest.importorskip("unicorn")
    from unicorn.arm64_const import UC_ARM64_REG_X3
    target, cave = 0x6E9F1E0, 0x97885B0
    code = p.gateway(cave, 0xAB8DA08, target, bytes.fromhex("830000b4"))
    engine = unicorn.Uc(unicorn.UC_ARCH_ARM64, unicorn.UC_MODE_ARM)
    engine.ctl_set_tcg_buffer_size(16 * 1024 * 1024)
    for page in {target & ~4095, cave & ~4095}:
        engine.mem_map(page, 4096)
    engine.mem_write(cave, code)
    engine.reg_write(UC_ARM64_REG_X3, item_pointer)
    reached = []

    def stop(current, pc, _size, _data):
        if pc in (target + 4, target + 16):
            reached.append(pc)
            current.emu_stop()

    engine.hook_add(unicorn.UC_HOOK_CODE, stop)
    engine.emu_start(cave + 20, 0, count=8)
    assert reached == [target + (4 if item_pointer else 16)]
    assert engine.reg_read(UC_ARM64_REG_X3) == item_pointer


def test_canonical_ios_plan_binds_formal_header_and_zero_fill_slots():
    plan, profile = p.make_plan(), p.load_profile()
    header = p.render_header(plan)
    assert hashlib.sha256(header).hexdigest() == "212032439cf2167fdcadf596fb82a09b5e522e9f1e1492561c3adaf4dfa524c8"
    assert header == (p.PROFILE.parent / "ios_profile.hpp").read_bytes()
    assert len(profile["aliases"]) == 314 and len(plan["entries"]) == 214
    data = profile["segments"]["__DATA"]
    for name, entry in plan["entries"].items():
        assert entry["slot"] >= max(data["section_end"], data["rva"] + data["filesize"])
        assert entry["slot"] + 8 <= data["rva"] + data["vmsize"]
        assert entry["original_callable"] == entry["gateway"] + 20
        code = bytes.fromhex(entry["gateway_hex"])
        words = struct.unpack("<" + str(len(code) // 4) + "I", code)
        if name == "shared_is_cached":
            assert len(code) == 32 and words[5] == 0xB4000043
            assert signed_branch_target(entry["gateway"] + 28, words[7]) == entry["rva"] + 16
        elif name == "mp4_video_frame_ready":
            # The real static callback begins CBZ X0,+40. Its relocated
            # zero-target and ordinary continuation occupy distinct branches.
            assert len(code) == 32 and words[5] == 0xB4000040
            assert signed_branch_target(entry["gateway"] + 28, words[7]) == entry["rva"] + 40
        else:
            assert len(code) == 28
            assert struct.pack("<I", words[5]).hex() == entry["original16"][:8]
        assert signed_branch_target(entry["rva"], int.from_bytes(bytes.fromhex(entry["patched_entry"]), "little")) == entry.get("relay_in", entry["gateway"])
        assert signed_branch_target(entry["gateway"] + 24, words[6]) == entry.get("relay_out", entry["rva"] + 4)
        assert profile["aliases"][name]["rva"] == entry["rva"]


def test_scene_origin_and_source_factory_observers_arm_before_font_startup():
    installer = (p.PROFILE.parent / "static_install.hpp").read_text()
    hooks = re.findall(r"HOOK\((\w+),", installer.split("Hook hooks[]={", 1)[1].split("};", 1)[0])
    early = ["mp4_scene_shader_loaded", "mp4_scene_shader_unloaded", "mp4_scene_shader_bundle_unload",
             "mp4_scene_shader_load", "mp4_shader_memory_sync", "mp4_shader_memory_async",
             "mp4_shader_file_async", "mp4_shader_bundle_result", "mp4_control_create",
             "mp4_animation_root_factory", "mp4_animation_clips_factory", "mp4_animation_infinite_factory",
             "mp4_animation_clip_factory", "mp4_animation_interval_add", "mp4_source_timeline_factory"]
    assert hooks[:len(early)] == early
    assert hooks.index("mp4_source_timeline_factory") < hooks.index("font_awake")
    publication = installer[installer.index("// All originals are valid"):]
    assert publication.index("__atomic_store_n") < publication.index("mp4_scene_shader_frontends_current()")
    assert "!mp4_scene_shader_origin_install()" in publication


def test_the_ios_library_uses_no_system_header(tmp_path):
    """The iOS build has no Apple SDK, so one unguarded include of a shared header stops it."""
    compiler = shutil.which("c++")
    if compiler is None:
        pytest.skip("A host C++ compiler is unavailable")
    ios = p.PROFILE.parent
    result = subprocess.run([compiler, "-E", "-nostdinc", "-nostdinc++", "-std=c++17", "-DIDOLY_DARWIN_BRIDGE=1", "-I", str(ios),
                             str(ios.parent / "native/bridge.cpp"), "-o", str(tmp_path / "bridge.ii")],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr


SAME_IDOL_APPENDED = ('same_idol_live_initialize', 'same_idol_tile_click', 'same_idol_place_reset', 'same_idol_sheet_button',
                      'same_idol_all_reset', 'same_idol_song', 'same_idol_row', 'same_idol_replace',
                      'same_idol_change', 'same_idol_actor')
GUEST_APPENDED = ('guest_collection_new', 'guest_tile_new', 'guest_voice_wait', 'guest_panorama_list', 'guest_panorama_tile',
                  'guest_panorama_voice')
PANORAMA_APPENDED = ('panorama_open', 'panorama_click', 'panorama_reset', 'panorama_reset_all',
                  'panorama_figure', 'panorama_row', 'panorama_change', 'panorama_actor')
ACTOR_APPENDED = ('mp4_actor_solis_late',)
PANORAMA_MP4_APPENDED = ('mp4_panorama_initialize', 'mp4_panorama_player_initialize', 'mp4_panorama_end', 'mp4_panorama_is_end')
INLINED_APPENDED = ('mp4_inlined_camera_end', 'mp4_inlined_panorama_open', 'mp4_inlined_live_end')
PHOTO_LABEL_APPENDED = ('label_layout', 'photo_upload', 'photo_download_url', 'resource_can_reach')
PHONE_APPENDED = ('phone_talk_step', 'phone_view_frame', 'phone_view_finish')


def before_inlined(profile):
    """The exact profile before the export followed the calls that the iOS compiler merged; no earlier gateway moved."""
    import json
    old = copy.deepcopy(profile)
    assert tuple(old['hook_names'][-3:]) == INLINED_APPENDED
    del old['hook_names'][-3:], old['mp4_inlined']
    for name in INLINED_APPENDED:
        del old['aliases'][name]
    old['gateway_region']['bytes'] -= 3 * 32
    old['slot_region']['bytes'] -= 3 * 8
    assert hashlib.sha256((json.dumps(old, indent=2) + '\n').encode()).hexdigest() == '224c0b8e90393b1d74b0df9dfdc499063718d94941792ad86ffbd56e56ce3c27'
    return old


def before_panorama_mp4(profile):
    """The exact profile before a 360 LIVE could be exported; no earlier gateway moved."""
    import json
    old = before_inlined(profile)
    assert tuple(old['hook_names'][-4:]) == PANORAMA_MP4_APPENDED
    del old['hook_names'][-4:], old['mp4_panorama']
    old['aliases'] = {name: row for name, row in old['aliases'].items() if not name.startswith('mp4_panorama_')}
    old['gateway_region']['bytes'] -= 4 * 32
    old['slot_region']['bytes'] -= 4 * 8
    assert hashlib.sha256((json.dumps(old, indent=2) + '\n').encode()).hexdigest() == 'dfc17b18910a619e040256280431a5d9160b4453f5b899827e4485fe2bced29e'
    return old


def before_panorama(profile):
    """The exact profile before one idol could take several places in 360 LIVE; no earlier gateway moved."""
    import json
    old = before_panorama_mp4(profile)
    assert tuple(old['hook_names'][-8:]) == PANORAMA_APPENDED
    del old['hook_names'][-8:], old['panorama_pick']
    for name in PANORAMA_APPENDED:
        del old['aliases'][name]
    old['gateway_region']['bytes'] -= 8 * 32
    old['slot_region']['bytes'] -= 8 * 8
    assert hashlib.sha256((json.dumps(old, indent=2) + '\n').encode()).hexdigest() == '7afbd3a1c2ad7b4f57e6ce26d2e3d7afe43fe59837df8d4dbe4a6c9525e07119'
    return old


def before_actor(profile):
    """The exact profile before the game's own actors could be exported; no earlier gateway moved."""
    import json
    old = before_panorama(profile)
    assert tuple(old['hook_names'][-1:]) == ACTOR_APPENDED
    del old['hook_names'][-1:], old['aliases'][ACTOR_APPENDED[0]]
    old['gateway_region']['bytes'] -= 32
    old['slot_region']['bytes'] -= 8
    assert hashlib.sha256((json.dumps(old, indent=2) + '\n').encode()).hexdigest() == 'cb6a086363d2ca5c8fb684cc0ea13fb39fec9e469f0ac71562faba603798deaf'
    return old


def before_guests(profile):
    """The exact profile before the guest tiles; no earlier gateway moved."""
    import json
    old = before_actor(profile)
    assert tuple(old['hook_names'][-6:]) == GUEST_APPENDED
    del old['hook_names'][-6:]
    old['gateway_region']['bytes'] -= 6 * 32
    old['slot_region']['bytes'] -= 6 * 8
    for name in (*GUEST_APPENDED, 'guest_user_character'):
        del old['aliases'][name]
    del old['guest_tiles']
    assert hashlib.sha256((json.dumps(old, indent=2) + '\n').encode()).hexdigest() == 'f03f5ba1dd2e0534a108b0dd78450023a166edd4ff5986b6427f1e4df37310fd'
    return old


def before_same_idol(profile):
    """The exact profile before one idol could take several places; no earlier gateway moved."""
    import json
    old = before_guests(profile)
    assert tuple(old['hook_names'][-len(SAME_IDOL_APPENDED):]) == SAME_IDOL_APPENDED
    del old['hook_names'][-len(SAME_IDOL_APPENDED):]
    old['gateway_region']['bytes'] -= len(SAME_IDOL_APPENDED) * 32
    old['slot_region']['bytes'] -= len(SAME_IDOL_APPENDED) * 8
    for name in (*SAME_IDOL_APPENDED, 'same_idol_set_index'):
        del old['aliases'][name]
    del old['same_idol_pick']
    assert hashlib.sha256((json.dumps(old, indent=2) + '\n').encode()).hexdigest() == '1374c50c962120b8590de6d27de2b9af65adfaa02fcf9cee0ddbafd37a0b5bda'
    return old


def before_photo_labels(profile):
    """The exact profile before photo saving and the label fix; no earlier gateway moved."""
    import json
    old = before_same_idol(profile)
    assert tuple(old['hook_names'][-4:]) == PHOTO_LABEL_APPENDED
    del old['hook_names'][-4:]
    old['gateway_region']['bytes'] -= 4 * 32
    old['slot_region']['bytes'] -= 4 * 8
    for name in (*PHOTO_LABEL_APPENDED, 'label_child_count', 'label_child_at'):
        del old['aliases'][name]
    for name in ('korean_labels', 'photo_pictures', 'local_resource_reachability'):
        del old[name]
    assert hashlib.sha256((json.dumps(old, indent=2) + '\n').encode()).hexdigest() == '75bcb99569f6d85357abb55f59ec9408a5bee46d86436e9ae6bd462eb2c85c1d'
    return old


def before_phone_subtitles(profile):
    """The exact profile before the phone rows; every earlier gateway keeps its place."""
    import json
    old = before_photo_labels(profile)
    assert tuple(old['hook_names'][-3:]) == PHONE_APPENDED
    del old['hook_names'][-3:]
    old['gateway_region']['bytes'] -= 3 * 32
    old['slot_region']['bytes'] -= 3 * 8
    old['aliases'] = {name: row for name, row in old['aliases'].items() if not name.startswith('phone_')}
    del old['phone_subtitles']
    assert hashlib.sha256((json.dumps(old, indent=2) + '\n').encode()).hexdigest() == '720032331d9300b003993d98d0fc1678ef309772072f0c33a9c8b4f493779dc7'
    return old


def header_before_phone_subtitles(plan):
    header = re.sub(r'^(inline constexpr Entry (?:same_idol|guest|panorama|mp4_panorama|mp4_inlined|mp4_actor_solis)_\w+\{[^\n]+\};|    (?:same_idol|guest|panorama|mp4_panorama|mp4_inlined|mp4_actor_solis)_\w+,)\n', '', p.render_header(plan).decode(), flags=re.M)
    assert hashlib.sha256(header.encode()).hexdigest() == '7398028a076caa11361459fcbf6b2bc76e5cca2d65c5020cb3f92dfa725ed3cf'
    header = re.sub(r'^(inline constexpr Entry (?:label|photo|resource)_\w+\{[^\n]+\};|    (?:label|photo|resource)_\w+,)\n', '', header, flags=re.M)
    assert hashlib.sha256(header.encode()).hexdigest() == '9c313547cb32a464e8762d897c77508f767c949feb222ea88e24026ab40802a5'
    header = re.sub(r'^(inline constexpr Entry phone_\w+\{[^\n]+\};|    phone_\w+,)\n', '', header, flags=re.M)
    assert hashlib.sha256(header.encode()).hexdigest() == '58532ccb2a282e49fe16fef236ddb6c501f0c99007a189d907f9ad4ca6f5b2b8'
    return header


def test_the_original_binary_audit_knows_the_current_profile(monkeypatch):
    """The audit itself needs the original client, so no other test notices when it is stale."""
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / 'tools'))
    import audit_ios_mp4_static_gateways as audit
    profile, plan = p.load_profile(), p.make_plan()
    before = copy.deepcopy(profile)
    assert audit.audit_profile(profile, plan) == [
        *INLINED_APPENDED, *PANORAMA_MP4_APPENDED, *PANORAMA_APPENDED, *ACTOR_APPENDED, *GUEST_APPENDED, *SAME_IDOL_APPENDED, *PHOTO_LABEL_APPENDED, *PHONE_APPENDED, 'mp4_director_play', 'mp4_reset_actor_model', 'mp4_timeline_play', 'mp4_video_behaviour_play']
    assert profile == before
    for change in (lambda: profile['hook_names'].append('phone_later'),
                   lambda: profile['aliases']['mp4_director_play'].update(rva=4)):
        change()
        with pytest.raises(AssertionError):
            audit.audit_profile(profile, plan)
        profile = copy.deepcopy(before)


def test_two_new_gateways_preserve_every_previous_profile_byte_and_mapping():
    profile, plan = p.load_profile(), p.make_plan()
    appended=('mp4_native_time','mp4_brain_update','mp4_shader_set','mp4_shader_reset','mp4_actor_process','mp4_actor_burst',*SCENE_APPENDED)
    assert (set(appended) - SCENE_SOURCE_ONLY).issubset(profile['hook_names'])
    assert SCENE_SOURCE_ONLY.isdisjoint(profile['hook_names'])
    old = before_phone_subtitles(profile)
    for name in appended:
        del old['aliases'][name]
        if name not in SCENE_SOURCE_ONLY:old['hook_names'].remove(name)
    hook_count = len(appended) - len(SCENE_SOURCE_ONLY)
    old['gateway_region']['bytes'] -= hook_count*32
    old['slot_region']['bytes'] -= hook_count*8
    del old['native_relay_region']
    del old['native_extra_relay_regions']
    import json
    assert hashlib.sha256((json.dumps(old, indent=2) + '\n').encode()).hexdigest() == '09c3106f3aef9f04ca6464b224455cb5a5ffa27ab8ded24d182a65c891242cdc'
    for index, name in enumerate(old['hook_names']):
        entry, row = plan['entries'][name], old['aliases'][name]
        assert 'relay_in' not in entry
        assert entry['gateway'] == old['gateway_region']['rva'] + 32 * index
        assert entry['slot'] == old['slot_region']['rva'] + 8 * index
        assert entry['gateway_hex'] == p.gateway(entry['gateway'], entry['slot'], row['rva'], bytes.fromhex(row['prefix16'][:8])).hex()


def test_native_time_uses_native_abi_two_range_checked_relays_and_no_managed_slot():
    profile, plan = p.load_profile(), p.make_plan()
    row, entry = profile['aliases']['mp4_native_time'], plan['entries']['mp4_native_time']
    assert row['rva'] == 0xcad01c and row['prefix16'] == '086440f908050091086400f908d040b9'
    assert row['native_parameter_registers'] == {'manager': 'X0', 'nativeWallTimestamp': 'D0'}
    assert row['registration_pointer_slot_rva'] is None and row['module'] is None
    assert {'metadata_method_index', 'type_definition_index', 'token_row', 'method_flags'}.isdisjoint(row)
    assert entry['gateway'] == 0x9788750 and entry['slot'] == 0xab8da78
    assert (entry['relay_in'], entry['relay_out']) == (0x8610a44, 0x8610a48)
    assert signed_branch_target(entry['relay_in'], int.from_bytes(bytes.fromhex(entry['relay_in_hex']), 'little')) == entry['gateway']
    assert signed_branch_target(entry['relay_out'], int.from_bytes(bytes.fromhex(entry['relay_out_hex']), 'little')) == row['rva'] + 4
    with pytest.raises(ValueError, match='out of range'):
        p.branch(row['rva'], entry['gateway'])
    with pytest.raises(ValueError, match='out of range'):
        p.branch(entry['gateway'] + 24, row['rva'] + 4)
    brain = profile['aliases']['mp4_brain_update']
    assert brain['rva'] == 0x33e8410 and brain['metadata_method_index'] == 194079
    assert brain['type_definition_index'] == 28296 and brain['method_flags'] == 134
    assert brain['parameter_count'] == 0 and brain['return_type'] == 'System.Void'
    assert brain['registration_pointer_slot_rva'] == 0xa32a0d0


@pytest.mark.parametrize('field,value', [('relay_in', 0x8610a48), ('relay_out', 0x8610a4c),
                                        ('relay_in_hex', '00000014'), ('relay_out_hex', '00000014')])
def test_forged_native_relays_are_rejected_by_complete_plan_validation(field, value):
    plan = p.make_plan()
    plan['entries']['mp4_native_time'][field] = value
    with pytest.raises(ValueError, match='pinned original'):
        p.validate_plan(plan)


def relay_macho_fixture():
    raw = bytearray(1024)
    uuid = bytes(range(16))
    struct.pack_into('<II', raw, 0, 0xfeedfacf, 0x0100000c)
    struct.pack_into('<II', raw, 16, 2, 24 + 72 + 160)
    struct.pack_into('<II16s', raw, 32, 0x1b, 24, uuid)
    struct.pack_into('<II16s4Q4I', raw, 56, 0x19, 232, b'__TEXT', 0, 1024, 0, 1024, 5, 5, 2, 0)
    for index, (name, start, size) in enumerate(((b'__gcc_except_tab', 700, 100), (b'__const', 900, 100))):
        struct.pack_into('<16s16sQQ', raw, 128 + index * 80, name, b'__TEXT', start, size)
    profile = {'target': {'uuid': uuid.hex()}, 'native_relay_region': {
        'name':'mp4_native_time','original_zero':True,'rva': 800, 'bytes': 8, 'gap_begin': 800, 'gap_end': 900,
        'after_section': '__gcc_except_tab', 'before_section': '__const'}}
    return raw, profile


def test_native_relay_requires_original_uuid_rx_mapping_and_excluded_zero_gap():
    raw, profile = relay_macho_fixture()
    p._validate_native_relay(raw, profile)


@pytest.mark.parametrize('name,rva,relay,abi', [
    ('mp4_capture_native_publication', 0xb04424, 0x8610a54, 'void(int32_t,void*)'),
    ('mp4_animation_output_target', 0xf3f980, 0x8610a5c, 'void(void*,void*)'),
    ('mp4_animation_output_create', 0xb576b8, 0x8610a64, 'bool(PlayableGraph16*,void*,PlayableOutput16*)'),
    ('mp4_audio_canonical_target', 0xfa3394, 0x8610a6c, 'void(void*)'),
    ('mp4_audio_source_process_target', 0xf91db8, 0x8610a74, 'void(void*)'),
    ('mp4_director_enqueue', 0xdc6448, 0x8610a7c, 'void(void*,uint32_t,const AnimationGraph16*)'),
    ('mp4_director_append_a', 0xdc66c0, 0x8610a84, 'void(void*,const AnimationGraph16*)'),
    ('mp4_director_append_b', 0xdc64ac, 0x8610a8c, 'void(void*,const AnimationGraph16*)'),
    ('mp4_director_collect', 0xdc5e4c, 0x8610a94, 'void(void*,void*)'),
    ('mp4_director_deferred_a', 0xdc65a4, 0x8610a9c, 'void(void*)'),
    ('mp4_director_deferred_b', 0xdc6520, 0x8610aa4, 'void(void*)'),
    ('mp4_director_graph_create', 0xdc6870, 0x8610aac, 'void*(void*,uintptr_t)'),
    ('mp4_animation_binding_build', 0xf0e458, 0x8610ab4, 'void(void*)'),
])
def test_exact_engine_hooks_have_native_abis_and_distinct_checked_relays(name, rva, relay, abi):
    profile, plan = p.load_profile(), p.make_plan()
    row, entry = profile['aliases'][name], plan['entries'][name]
    assert row['rva'] == rva and row['native_abi'] == abi
    assert row['module'] is None and row['registration_pointer_slot_rva'] is None
    assert {'metadata_method_index', 'type_definition_index', 'token_row', 'method_flags'}.isdisjoint(row)
    assert (entry['relay_in'], entry['relay_out']) == (relay, relay + 4)
    for key, target in (('relay_in', entry['gateway']), ('relay_out', rva + 4)):
        assert signed_branch_target(entry[key], int.from_bytes(bytes.fromhex(entry[key + '_hex']), 'little')) == target


@pytest.mark.parametrize('change', ['unknown', 'reorder', 'extra', 'gap', 'offset', 'overlap'])
def test_only_fourteen_named_ordered_native_extra_roles_are_accepted(change):
    profile = copy.deepcopy(p.load_profile())
    extra = profile['native_extra_relay_regions']
    if change == 'unknown': extra[1]['name'] = 'any_native_hook'
    elif change == 'reorder': extra[1], extra[2] = extra[2], extra[1]
    elif change == 'extra': extra.append(copy.deepcopy(extra[-1]))
    elif change == 'gap': extra[1]['gap_end'] += 4
    elif change == 'offset': extra[1]['rva'] += 4
    else: extra[2]['rva'] = extra[1]['rva']
    with pytest.raises(ValueError): p._profile_native_relays(profile)


@pytest.mark.parametrize('kind', ['uuid', 'protection', 'overlap', 'gap_boundary', 'nonzero', 'sections_bound', 'command_bound'])
def test_bad_relay_mapping_rejected_before_any_owned_buffer_write(monkeypatch, kind):
    raw, profile = relay_macho_fixture()
    if kind == 'uuid':
        raw[40] ^= 1
    elif kind == 'protection':
        struct.pack_into('<I', raw, 56 + 60, 3)
    elif kind == 'overlap':
        struct.pack_into('<Q', raw, 128 + 40, 108)
    elif kind == 'gap_boundary':
        profile['native_relay_region']['gap_end'] = 899
    elif kind == 'nonzero':
        raw[804] = 1
    elif kind == 'sections_bound':
        struct.pack_into('<I', raw, 56 + 64, 128)
    else:
        struct.pack_into('<I', raw, 56 + 4, 4096)
    profile['aliases'] = {}
    profile['gateway_region'] = {'rva': 1000, 'bytes': 24}
    monkeypatch.setattr(p, 'validate_plan', lambda _: None)
    monkeypatch.setattr(p, 'load_profile', lambda: profile)
    monkeypatch.setattr(p, 'SOURCE_SHA256', hashlib.sha256(raw).hexdigest())
    before = bytes(raw)
    with pytest.raises(ValueError):
        p.patch_presentation(raw, {'entries': {}, 'profile_header_sha256': 'a' * 64}, in_place=True)
    assert bytes(raw) == before


def test_shared_cache_hooks_preserve_real_settings_and_loader_boundaries():
    profile, plan = p.load_profile(), p.make_plan()
    aliases = profile["aliases"]
    hooks = {"shared_setup", "shared_is_cached", "shared_file_path",
             "shared_pre_download", "shared_downloader_update"}
    binds = {"shared_settings_set", "shared_bundle_item", "shared_resource_item",
             "shared_resource_filename", "shared_string_new"}
    assert hooks <= plan["entries"].keys()
    assert binds.isdisjoint(plan["entries"])
    assert aliases["shared_setup"]["parameters"][0]["type_name"] == "Octo.OctoFullSettings"
    assert aliases["shared_settings_set"]["rva"] == 0x6E7F580
    assert aliases["shared_settings_set"]["prefix16"].startswith("01e00039c0035fd6")
    assert aliases["shared_pre_download"]["parameters"][1]["type_name"] == "System.Action<Octo.DownloadError>"
    assert aliases["shared_pre_download"]["parameters"][3]["type_name"] == "System.Boolean"
    assert aliases["shared_resource_filename"]["name"] == "Octo.Loader.OctoResourceLoader.GetStorageFileName"
    assert aliases["shared_string_new"]["export_trie_and_symtab_agree"] is True
    installer = (p.PROFILE.parent / "static_install.hpp").read_text()
    assert installer.index("load_calls();") < installer.index("shared_cache_load_calls();")
    assert installer.index("shared_cache_load_calls();") < installer.index("__atomic_store_n")
    assert profile["shared_resource_cache"]["settings_caching_type_width_bytes"] == 1
    assert profile["shared_resource_cache"]["runtime_device_validation"] is False


def test_offline_mv_hooks_append_only_and_preserve_final_camera_value_type_abi():
    profile, plan = p.load_profile(), p.make_plan()
    hooks = ("mp4_presenter_update", "mp4_capture_pass", "mp4_end_camera")
    assert tuple(profile["hook_names"][46:49]) == hooks
    expected = ((0x30F1EE4, False, []),
                (0x76798D8, False, ["UnityEngine.Rendering.ScriptableRenderContext",
                                   "UnityEngine.Rendering.Universal.RenderingData&"]),
                (0x7884124, True, ["UnityEngine.Rendering.ScriptableRenderContext",
                                 "UnityEngine.Camera"]))
    for index, (name, (rva, is_static, parameters)) in enumerate(zip(hooks, expected), 46):
        method, gate = profile["aliases"][name], plan["entries"][name]
        assert method["rva"] == rva
        assert bool(method["method_flags"] & 0x10) is is_static
        assert [row["type_name"] for row in method["parameters"]] == parameters
        assert method["return_type"] == "System.Void"
        assert gate["gateway"] == profile["gateway_region"]["rva"] + index * 32
        assert gate["slot"] == profile["slot_region"]["rva"] + index * 8
        assert len(bytes.fromhex(gate["gateway_hex"])) == 28
    assert profile["offline_mv_export"]["runtime_device_validation"] is False


def test_desktop_orientation_contract_preserves_original_task_and_input_getters():
    profile, plan = p.load_profile(), p.make_plan()
    aliases = profile["aliases"]
    for name in ("rotation_wait", "rotation_wait_label", "rotation_wait_simple", "rotation_wait_preview"):
        assert aliases[name]["return_type"] == "Cysharp.Threading.Tasks.UniTask"
        assert aliases[name]["parameters"][-1]["type_name"] == "System.Threading.CancellationToken"
        assert name in plan["entries"]
    assert aliases["rotation_wait_label"]["parameters"][1]["type_name"] == "System.String"
    assert aliases["rotation_wait_simple"]["parameters"][1]["type_name"] == "System.Boolean"
    assert aliases["rotation_wait_preview"]["parameters"][1]["type_name"] == "System.Boolean"
    assert aliases["orientation_token_cancelled"]["return_type"] == "System.Boolean"
    assert aliases["orientation_internal_move"]["name"].endswith("<InternalSetOrientationAsync>d__24.MoveNext")
    assert all(name not in plan["entries"] for name in ("screen_width", "screen_height", "orientation_set_async"))
    assert not any("Input.get_deviceOrientation" in a["name"] for a in aliases.values())
    assert profile["orientation_adapter"]["minimum_original_Unity_frames_before_ready"] == 2
    assert aliases["aspect_reset"]["name"] == "UnityEngine.Camera.ResetAspect"
    assert aliases["mv_ui_initialize"]["name"] == "Solis.OutGame.LivePlayerUIView.Initialize"
    assert aliases["mv_ui_hide"]["parameter_count"] == 2


def test_shared_preview_UI_default_is_scoped_to_original_bind_and_reactive_model():
    profile, plan = p.load_profile(), p.make_plan()
    aliases = profile["aliases"]
    assert aliases["preview_ui_bind"]["name"] == "Solis.Photography.PhotographyPreviewContentPresenter.Bind"
    assert aliases["preview_ui_bind"]["parameter_count"] == 0
    assert "preview_ui_bind" in plan["entries"]
    assert aliases["preview_ui_get"]["name"] == "Solis.Photography.PhotographyPreviewContentModel.get_IsUIActive"
    assert aliases["preview_ui_set"]["name"] == "Solis.Photography.PhotographyPreviewContentModel.set_IsUIActive"
    assert aliases["preview_ui_set"]["parameters"][0]["type_name"] == "System.Boolean"
    assert "preview_ui_get" not in plan["entries"] and "preview_ui_set" not in plan["entries"]
    assert profile["preview_default_off"]["UI_On_and_Off_original_handlers_retained"] is True
    assert profile["preview_default_off"]["paid_capture_and_selection_menus_changed"] is False


def test_costume_sort_uses_original_typed_method_and_appends_one_static_gateway():
    profile, plan = p.load_profile(), p.make_plan()
    aliases = profile["aliases"]
    for name, rva, row in (("costume_sorted", 0x1DDCE78, 61471),
                           ("costume_order_sorted", 0x1DDCF98, 61472)):
        method = aliases[name]
        assert method["rva"] == rva and method["token_row"] == row
        assert method["type_definition_index"] == 12828
        assert method["parameter_count"] == 1 and method["method_flags"] & 0x10 == 0
        assert method["parameters"] == [{"name": "characterId", "metadata_type_index": 74127,
                                           "type_name": "System.String"}]
        assert method["return_type_index"] == 25377
        assert method["prefix16"] == "f85fbca9f65701a9f44f02a9fd7b03a9"
    assert "costume_sorted" in plan["entries"] and "costume_order_sorted" not in plan["entries"]
    hook = plan["entries"]["costume_sorted"]
    assert hook["gateway"] == profile["gateway_region"]["rva"] + 31 * 32
    assert hook["slot"] == profile["slot_region"]["rva"] + 31 * 8
    assert profile["gateway_region"]["bytes"] == 214 * 32
    assert profile["slot_region"]["bytes"] == 214 * 8
    assert profile["media_costume_sort"]["same_character_predicate"] is True
    assert profile["media_costume_sort"]["account_data_or_acquisition_timestamps_changed"] is False
    installer = (p.PROFILE.parent / "static_install.hpp").read_text()
    installed = re.findall(r"HOOK\((\w+),", installer)
    # Reserved typed gateways remain dormant while the finite Fresh source
    # path installs only its required original mutation/observation hooks.
    dormant = {
        "mp4_animation_binding_build", "mp4_animation_output_create", "mp4_animation_output_target",
        "mp4_gobo_disable", "mp4_gobo_late_update", "mp4_monitor_graphic_rebuild", "mp4_monitor_image_apply",
        "mp4_monitor_pool_clear", "mp4_monitor_pool_get", "mp4_monitor_pool_release",
        "mp4_monitor_tv_disable", "mp4_monitor_tv_update_texture", "mp4_video_error",
        "mp4_video_image_enable", "mp4_video_image_late", "mp4_video_mixer_create",
        "mp4_video_playable_create", "mp4_video_playable_destroy", "mp4_video_prepare_frame",
        "mp4_video_process_frame", "mp4_video_set_external_reference_time", "mp4_video_set_loop",
        "mp4_video_set_play_on_awake", "mp4_video_set_skip", "mp4_video_set_time",
        "mp4_video_set_wait_first", "mp4_video_step", "mp4_video_sync",
    }
    installed = set(installed) - {"entry"}
    assert dormant.isdisjoint(installed)
    assert installed | dormant == set(plan["entries"])


def test_plan_mutation_and_unrecognized_native_are_rejected_before_patch():
    original = p.make_plan()
    for mutate in (lambda x: x["entries"]["q_set"].update(slot=1),
                   lambda x: x.update(schema=True), lambda x: x.update(unknown=True),
                   lambda x: x.update(source_unity_sha256="0" * 64)):
        changed = copy.deepcopy(original)
        mutate(changed)
        with pytest.raises(ValueError):
            p.validate_plan(changed)
    with pytest.raises(ValueError, match="requires the original"):
        p.patch_presentation(b"not a UnityFramework", original)


def test_prepare_preserves_existing_output_and_dangling_links(tmp_path):
    header = tmp_path / "ios_profile.hpp"
    header.symlink_to(tmp_path / "missing")
    with pytest.raises(ValueError, match="unused"):
        p.prepare_presentation(tmp_path / "unread-input.ipa", tmp_path / "plan.json", header)
    assert header.is_symlink() and not (tmp_path / "plan.json").exists()


def test_gateway_and_slot_declared_extents_cover_every_hook(monkeypatch):
    original = p.load_profile()
    assert original["gateway_region"]["bytes"] == 214 * 32
    assert original["slot_region"]["bytes"] == 214 * 8
    for region, length in (("gateway_region", 32 * 32), ("slot_region", 32 * 8)):
        changed = copy.deepcopy(original)
        changed[region]["bytes"] = length
        monkeypatch.setattr(p, "load_profile", lambda: changed)
        with pytest.raises(ValueError, match="Gateway would overlap"):
            p.make_plan()


def mutable_patch_fixture(monkeypatch, *, size=512):
    """Small typed-profile substitute to exercise write ownership and ordering."""
    raw = bytearray(b'\xaa' * size)
    raw[32:48] = bytes(range(16)); raw[64:80] = bytes(range(16, 32))
    struct.pack_into('<QQ', raw, 128, 32, 64)
    raw[192:256] = b'\0' * 64
    profile = {'aliases': {
        'first': {'rva': 32, 'prefix16': raw[32:48].hex(), 'registration_pointer_slot_rva': 128},
        'last': {'rva': 64, 'prefix16': raw[64:80].hex(), 'registration_pointer_slot_rva': 136},
    }, 'gateway_region': {'rva': 192, 'bytes': 64}}
    plan = {'entries': {
        name: {'rva': offset, 'patched_entry': '00000014', 'gateway': 192+32*n,
               'gateway_hex': bytes(range(28)).hex()}
        for n, (name, offset) in enumerate((('first', 32), ('last', 64)))
    }, 'profile_header_sha256': 'a' * 64}
    monkeypatch.setattr(p, 'validate_plan', lambda _: None)
    monkeypatch.setattr(p, 'load_profile', lambda: profile)
    monkeypatch.setattr(p, 'SOURCE_SHA256', hashlib.sha256(raw).hexdigest())
    return bytes(raw), profile, plan


def test_in_place_owned_output_matches_immutable_default_without_native_sized_copy(monkeypatch):
    raw, _, plan = mutable_patch_fixture(monkeypatch, size=1024*1024)
    original = bytearray(raw)
    expected, expected_report = p.patch_presentation(original, plan)
    assert type(expected) is bytes and original == raw
    owned = bytearray(raw)
    tracemalloc.start()
    result, report = p.patch_presentation(owned, plan, in_place=True)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert result is owned and type(result) is bytearray
    assert result == expected and report == expected_report
    assert original == raw and peak < 64*1024


@pytest.mark.parametrize('kind', ['late_prefix', 'registration', 'slack', 'late_code', 'late_bounds'])
def test_in_place_rejections_leave_all_caller_owned_bytes_unchanged(monkeypatch, kind):
    raw, profile, plan = mutable_patch_fixture(monkeypatch)
    owned = bytearray(raw)
    if kind == 'late_prefix':
        profile['aliases']['last']['prefix16'] = '00' * 16
    elif kind == 'registration':
        profile['aliases']['last']['registration_pointer_slot_rva'] = 128
    elif kind == 'slack':
        owned[224] = 1
        monkeypatch.setattr(p, 'SOURCE_SHA256', hashlib.sha256(owned).hexdigest())
    elif kind == 'late_code':
        plan['entries']['last']['gateway_hex'] = 'not hex'
    else:
        plan['entries']['last']['gateway'] = len(owned) - 1
    before = bytes(owned)
    with pytest.raises(ValueError):
        p.patch_presentation(owned, plan, in_place=True)
    assert owned == before


def test_in_place_requires_explicit_boolean_and_owned_bytearray_before_validation():
    for value in (b'not owned', memoryview(b'not owned')):
        with pytest.raises(ValueError, match='owned bytearray'):
            p.patch_presentation(value, {}, in_place=True)
    for value in (1, 'yes', None):
        with pytest.raises(ValueError, match='boolean'):
            p.patch_presentation(bytearray(), {}, in_place=value)


def test_new_stage_and_fixed_aliases_preserve_previous_sixty_two_mappings():
    profile,plan=p.load_profile(),p.make_plan();old=before_phone_subtitles(profile)
    for name in SCENE_APPENDED:
        del old['aliases'][name]
        if name not in SCENE_SOURCE_ONLY:old['hook_names'].remove(name)
    hook_count = len(SCENE_APPENDED) - len(SCENE_SOURCE_ONLY)
    old['gateway_region']['bytes']-=hook_count*32;old['slot_region']['bytes']-=hook_count*8
    del old['native_extra_relay_regions']
    import json
    assert hashlib.sha256((json.dumps(old,indent=2)+'\n').encode()).hexdigest()=='60ecc264edd253ed482519c1035264647c8e67b960fe5b3b99e1c909d9a309b0'
    for index,name in enumerate(old['hook_names']):
        assert plan['entries'][name]['gateway']==old['gateway_region']['rva']+32*index
        assert plan['entries'][name]['slot']==old['slot_region']['rva']+8*index
    fixed=profile['aliases']['mp4_fixed_loop_condition'];gate=plan['entries']['mp4_fixed_loop_condition']
    assert fixed['native_abi']=='bool(void)' and fixed['native_parameter_registers']=={}
    assert fixed['rva']==0xccc210 and fixed['registration_pointer_slot_rva'] is None
    assert (gate['relay_in'],gate['relay_out'])==(0x8610a4c,0x8610a50)
    assert profile['aliases']['mp4_psyllium_execute']['native_abi']=='void(void*,ScriptableRenderContext8,void*,const MethodInfo*)'
    assert profile['aliases']['mp4_particle_simulate']['native_abi']=='void(void*,float,bool,bool,bool,const MethodInfo*)'


def test_video_frame_callbacks_and_update_observer_keep_actual_typed_roles():
    profile, plan = p.load_profile(), p.make_plan()
    assert 'mp4_video_update' in profile['hook_names']
    assert 'mp4_video_update' in plan['entries']
    assert profile['aliases']['mp4_video_update']['name'].endswith('.UpdateVideo')
    for name, count in (('mp4_video_prepare_frame', 2), ('mp4_video_process_frame', 3)):
        row = profile['aliases'][name]
        assert row['parameter_count'] == count
        assert [param['type_name'] for param in row['parameters'][:2]] == [
            'UnityEngine.Playables.Playable', 'UnityEngine.Playables.FrameData']
        assert 'Playable16,FrameData64' in row['native_abi']
        assert name in plan['entries']


@pytest.mark.parametrize('alias', [name for name in SCENE_APPENDED if name not in SCENE_SOURCE_ONLY])
def test_selected_stage_and_fixed_gateways_preserve_actual_native_argument_registers(alias):
    """Execute packaged replacement dispatch with real pointer/float ABI lanes."""
    unicorn=pytest.importorskip('unicorn')
    from unicorn import arm64_const as r
    profile,plan=p.load_profile(),p.make_plan();entry=plan['entries'][alias]
    handler=0x10001000;stack=0x10010000
    machine=unicorn.Uc(unicorn.UC_ARCH_ARM64,unicorn.UC_MODE_ARM)
    machine.ctl_set_tcg_buffer_size(16*1024*1024)
    pages={entry['rva']&~4095,entry['gateway']&~4095,(entry['gateway']+len(bytes.fromhex(entry['gateway_hex']))-1)&~4095,entry['slot']&~4095,handler&~4095,stack}
    if 'relay_in' in entry:pages.add(entry['relay_in']&~4095)
    for page in pages:machine.mem_map(page,4096)
    machine.mem_write(entry['rva'],bytes.fromhex(entry['patched_entry']))
    machine.mem_write(entry['gateway'],bytes.fromhex(entry['gateway_hex']))
    machine.mem_write(entry['slot'],struct.pack('<Q',handler))
    if 'relay_in' in entry:
        for key in ('relay_in','relay_out'):machine.mem_write(entry[key],bytes.fromhex(entry[key+'_hex']))
    pointers=[0x22334400+index*0x100 for index in range(8)]
    vectors=[(0x1234567812345678<<64)|0x3f400000+index for index in range(8)]
    for index,value in enumerate(pointers):machine.reg_write(getattr(r,'UC_ARM64_REG_X'+str(index)),value)
    for index,value in enumerate(vectors):machine.reg_write(getattr(r,'UC_ARM64_REG_Q'+str(index)),value)
    machine.reg_write(r.UC_ARM64_REG_SP,stack+4096)
    observed=[]
    def entered(current,pc,_size,_data):
        if pc==handler:
            observed.append(pc);current.emu_stop()
    machine.hook_add(unicorn.UC_HOOK_CODE,entered)
    machine.emu_start(entry['rva'],0,count=12)
    assert observed==[handler]
    for index,value in enumerate(pointers):assert machine.reg_read(getattr(r,'UC_ARM64_REG_X'+str(index)))==value
    for index,value in enumerate(vectors):assert machine.reg_read(getattr(r,'UC_ARM64_REG_Q'+str(index)))==value
    assert machine.reg_read(r.UC_ARM64_REG_SP)==stack+4096


CHILD_NATIVE_ROLES = (
    ('mp4_director_enqueue', {'manager': 'X0', 'operation': 'W1', 'graphPointer': 'X2'}),
    ('mp4_director_append_a', {'manager': 'X0', 'graphPointer': 'X1'}),
    ('mp4_director_append_b', {'manager': 'X0', 'graphPointer': 'X1'}),
    ('mp4_director_collect', {'temporary': 'X0', 'queue': 'X1'}),
    ('mp4_director_deferred_a', {'manager': 'X0'}),
    ('mp4_director_deferred_b', {'manager': 'X0'}),
    ('mp4_director_graph_create', {'manager': 'X0', 'name': 'X1'}),
)


def test_required_child_native_roles_extend_only_ios_and_keep_exact_relay_order():
    import json
    profile = p.load_profile()
    android = json.loads((p.PROFILE.parent.parent / 'native/profile.json').read_text())
    assert len(android['aliases']) == 290
    relays = p._profile_native_relays(profile)
    assert len(relays) == 15
    assert relays[0]['rva'] == 0x8610a44 and relays[-1]['rva'] + 8 == 0x8610abc
    assert [row['name'] for row in relays[7:14]] == [name for name, _ in CHILD_NATIVE_ROLES]
    for name, registers in CHILD_NATIVE_ROLES:
        assert name not in android['aliases']
        row = profile['aliases'][name]
        assert row['native_parameter_registers'] == registers
        assert row['source'] == 'pinned_original_engine_native'
        assert row['module'] is None and row['registration_pointer_slot_rva'] is None
        assert 'parameter_count' not in row and 'return_type_index' not in row


def test_fresh_binding_builder_uses_actual_native_animator_only_and_last_relay():
    import json
    profile = p.load_profile()
    row = profile['aliases']['mp4_animation_binding_build']
    android = json.loads((p.PROFILE.parent.parent / 'native/profile.json').read_text())
    assert 'mp4_animation_binding_build' not in android['aliases']
    assert row['rva'] == 0xf0e458
    assert row['prefix16'] == 'ff4302d1fa6704a9f85f05a9f65706a9'
    assert row['native_abi'] == 'void(void*)'
    assert row['native_parameter_registers'] == {'nativeAnimator': 'X0'}
    assert row['source'] == 'pinned_original_engine_native'
    assert row['module'] is None and row['registration_pointer_slot_rva'] is None
    assert 'parameter_count' not in row and 'return_type_index' not in row
    assert p._profile_native_relays(profile)[-1]['name'] == 'mp4_animation_binding_build'


@pytest.mark.parametrize('index', range(14))
def test_every_native_extra_role_rejects_an_unapproved_identity(index):
    profile = copy.deepcopy(p.load_profile())
    profile['native_extra_relay_regions'][index]['name'] = 'unapproved_native_role'
    with pytest.raises(ValueError, match='identity'):
        p._profile_native_relays(profile)


@pytest.mark.parametrize('name', [name for name, _ in CHILD_NATIVE_ROLES] + ['mp4_animation_binding_build'])
def test_required_child_native_original_fallback_executes_one_displaced_prologue(name):
    """Execute ordinary null-slot dispatch through the real range relay pair."""
    unicorn = pytest.importorskip('unicorn')
    from unicorn import arm64_const as r
    entry = p.make_plan()['entries'][name]
    machine = unicorn.Uc(unicorn.UC_ARCH_ARM64, unicorn.UC_MODE_ARM)
    machine.ctl_set_tcg_buffer_size(16 * 1024 * 1024)
    stack = 0x10010000
    code = bytes.fromhex(entry['gateway_hex'])
    pages = {entry['rva'] & ~4095, entry['gateway'] & ~4095,
             (entry['gateway'] + len(code) - 1) & ~4095,
             entry['slot'] & ~4095, entry['relay_in'] & ~4095, stack}
    for page in pages:
        machine.mem_map(page, 4096)
    machine.mem_write(entry['rva'], bytes.fromhex(entry['patched_entry']))
    machine.mem_write(entry['gateway'], code)
    machine.mem_write(entry['slot'], bytes(8))
    for key in ('relay_in', 'relay_out'):
        machine.mem_write(entry[key], bytes.fromhex(entry[key + '_hex']))
    initial = [0x22334400 + index * 0x100 for index in range(31)]
    for index, value in enumerate(initial):
        machine.reg_write(getattr(r, 'UC_ARM64_REG_X' + str(index)), value)
    machine.reg_write(r.UC_ARM64_REG_SP, stack + 4096)
    trace = []
    def observe(current, pc, _size, _data):
        trace.append(pc)
        if pc == entry['rva'] + 4:
            current.emu_stop()
    machine.hook_add(unicorn.UC_HOOK_CODE, observe)
    machine.emu_start(entry['rva'], 0, count=20)
    assert trace.count(entry['rva']) == trace.count(entry['gateway'] + 20) == trace.count(entry['rva'] + 4) == 1
    word = int.from_bytes(bytes.fromhex(entry['original16'][:8]), 'little')
    if name == 'mp4_animation_binding_build':
        assert word == 0xd10243ff  # SUB SP,SP,#0x90, no pointer/MI adaptation
        assert p._displaced_allowed(word)
        assert machine.reg_read(r.UC_ARM64_REG_SP) == stack + 4096 - 0x90
    else:
        assert word & 0xffc003e0 == 0xa98003e0  # STP Xt,Xt2,[SP,#negative]!
        immediate = (word >> 15) & 127
        if immediate & 64:
            immediate -= 128
        expected_sp = stack + 4096 + immediate * 8
        assert machine.reg_read(r.UC_ARM64_REG_SP) == expected_sp
        left, right = word & 31, (word >> 10) & 31
        assert struct.unpack('<QQ', machine.mem_read(expected_sp, 16)) == (initial[left], initial[right])
    for index, value in enumerate(initial):
        if index != 16:  # gateway scratch register, never a native7 ABI input
            assert machine.reg_read(getattr(r, 'UC_ARM64_REG_X' + str(index))) == value


def test_video_behaviour_play_appends_one_exact_original_gateway():
    """The real source callback adds one slot without moving any prior hook."""
    import json
    ios, plan = p.load_profile(), p.make_plan()
    android = json.loads((p.PROFILE.parent.parent / 'native/profile.json').read_text())
    alias = 'mp4_video_behaviour_play'
    for profile, rva, mid, slot, prefix in (
        (android, '0x8812de4', 158423, '0x9fc38d0', 'fe57bea9f44f01a9f5c200d0f48600f0'),
        (ios, 0x6f625bc, 158842, 0xa72da10, 'f657bda9f44f01a9fd7b02a9fd830091'),
    ):
        row = profile['aliases'][alias]
        assert row['name'] == 'Solis.Timeline.SolisVideoPlayerTrackBehaviour.OnBehaviourPlay'
        assert (row['rva'], row['metadata_method_index'], row['registration_pointer_slot_rva']) == (rva, mid, slot)
        assert row['token_row'] == 825 and row['parameter_count'] == 2
        assert row['method_flags'] & 0x10 == 0 and row['return_type'] == 'System.Void'
        assert row['prefix16'] == prefix
        assert [arg.get('type', arg.get('type_name')) for arg in row['parameters']] == [
            'UnityEngine.Playables.Playable', 'UnityEngine.Playables.FrameData']
        assert row['native_abi'] == 'void(void*,Playable16,FrameData64,const MethodInfo*)'
    old = before_phone_subtitles(ios)
    del old['aliases']['mp4_director_play']
    assert old['hook_names'].pop() == 'mp4_director_play'
    old['gateway_region']['bytes'] -= 32
    old['slot_region']['bytes'] -= 8
    del old['aliases']['mp4_reset_actor_model']
    assert old['hook_names'].pop() == 'mp4_reset_actor_model'
    old['gateway_region']['bytes'] -= 32
    old['slot_region']['bytes'] -= 8
    del old['aliases']['mp4_timeline_play']
    assert old['hook_names'].pop() == 'mp4_timeline_play'
    old['gateway_region']['bytes'] -= 32
    old['slot_region']['bytes'] -= 8
    del old['aliases'][alias]
    assert old['hook_names'].pop() == alias
    old['gateway_region']['bytes'] -= 32
    old['slot_region']['bytes'] -= 8
    assert hashlib.sha256((json.dumps(old, indent=2) + '\n').encode()).hexdigest() == '53df619e3bdba53f3e2c9149504d3b21180698667f5cbe50b2cca2a10e050d74'
    assert len(old['hook_names']) == 171
    for index, name in enumerate(old['hook_names']):
        row = plan['entries'][name]
        assert row['gateway'] == old['gateway_region']['rva'] + 32 * index
        assert row['slot'] == old['slot_region']['rva'] + 8 * index
        assert row['original16'] == old['aliases'][name]['prefix16']
    header = header_before_phone_subtitles(plan)
    header = re.sub(r'^inline constexpr Entry mp4_director_play\{[^\n]+\};\n', '', header, flags=re.M)
    header = header.replace('    mp4_director_play,\n', '')
    header = re.sub(r'^inline constexpr Entry mp4_reset_actor_model\{[^\n]+\};\n', '', header, flags=re.M)
    header = header.replace('    mp4_reset_actor_model,\n', '')
    header = re.sub(r'^inline constexpr Entry mp4_timeline_play\{[^\n]+\};\n', '', header, flags=re.M)
    header = header.replace('    mp4_timeline_play,\n', '')
    header = re.sub(r'^inline constexpr Entry '+alias+r'\{[^\n]+\};\n', '', header, flags=re.M)
    header = header.replace('    '+alias+',\n', '')
    assert hashlib.sha256(header.encode()).hexdigest() == 'f3b04228764ee2a7da999218b64ff4c96c6590e646e2cd1c8d969d270b4a4209'


def test_timeline_play_appends_one_exact_void_gateway_preserving_previous_172():
    import json
    ios, plan = p.load_profile(), p.make_plan()
    android = json.loads((p.PROFILE.parent.parent / 'native/profile.json').read_text())
    alias = 'mp4_timeline_play'
    for profile, rva, mid, slot, prefix in (
        (android, '0x923accc', 195577, '0xa04a7b0', 'fe57bea9f44f01a935720090b43500f0'),
        (ios, 0x7bc8204, 196009, 0xa7b4e10, 'f657bda9f44f01a9fd7b02a9fd830091'),
    ):
        row = profile['aliases'][alias]
        assert row['name'] == 'VL.Timeline.VLTimelineController.Play'
        assert (row['rva'], row['metadata_method_index'], row['registration_pointer_slot_rva']) == (rva, mid, slot)
        assert row['token_row'] == 899 and row['parameter_count'] == 0 and row['parameters'] == []
        assert row['method_flags'] & 0x10 == 0 and row['return_type'] == 'System.Void'
        assert row['prefix16'] == prefix and row['native_abi'] == 'void(void*,const MethodInfo*)'
    old = before_phone_subtitles(ios)
    del old['aliases']['mp4_director_play']
    assert old['hook_names'].pop() == 'mp4_director_play'
    old['gateway_region']['bytes'] -= 32
    old['slot_region']['bytes'] -= 8
    del old['aliases']['mp4_reset_actor_model']
    assert old['hook_names'].pop() == 'mp4_reset_actor_model'
    old['gateway_region']['bytes'] -= 32
    old['slot_region']['bytes'] -= 8
    del old['aliases'][alias]
    assert old['hook_names'].pop() == alias
    old['gateway_region']['bytes'] -= 32
    old['slot_region']['bytes'] -= 8
    assert hashlib.sha256((json.dumps(old, indent=2) + '\n').encode()).hexdigest() == '9ca80b8802e138e30047cace2d0ce44ef5e452c2a1a23ffebfc768eeaf96186d'
    assert len(old['hook_names']) == 172
    for index, name in enumerate(old['hook_names']):
        row = plan['entries'][name]
        assert row['gateway'] == old['gateway_region']['rva'] + 32 * index
        assert row['slot'] == old['slot_region']['rva'] + 8 * index
        assert row['original16'] == old['aliases'][name]['prefix16']
    header = header_before_phone_subtitles(plan)
    header = re.sub(r'^inline constexpr Entry mp4_director_play\{[^\n]+\};\n', '', header, flags=re.M)
    header = header.replace('    mp4_director_play,\n', '')
    header = re.sub(r'^inline constexpr Entry mp4_reset_actor_model\{[^\n]+\};\n', '', header, flags=re.M)
    header = header.replace('    mp4_reset_actor_model,\n', '')
    header = re.sub(r'^inline constexpr Entry '+alias+r'\{[^\n]+\};\n', '', header, flags=re.M)
    header = header.replace('    '+alias+',\n', '')
    assert hashlib.sha256(header.encode()).hexdigest() == 'c594e50131bc72476f85899a2ca52bf8f829adbc20e46765f7ef08f48e222f62'


def test_reset_actor_model_appends_exact_void_gateway_preserving_previous_173():
    import json
    ios, plan = p.load_profile(), p.make_plan()
    android = json.loads((p.PROFILE.parent.parent / 'native/profile.json').read_text())
    alias = 'mp4_reset_actor_model'
    for profile, rva, mid, token, slot, prefix in (
        (android, '0x888d120', 161177, 3579, '0x9fc8ee0', 'ffc301d1fe2300f9f65705a9f44f06a9'),
        (ios, 0x6fedddc, 161597, 3580, 0xa733028, 'ff8301d1f65703a9f44f04a9fd7b05a9'),
    ):
        row = profile['aliases'][alias]
        assert row['name'] == 'Solis.Common.Live.SolisLivePlayerBase.ResetActorModel'
        assert (row['rva'], row['metadata_method_index'], row['registration_pointer_slot_rva']) == (rva, mid, slot)
        assert row['token_row'] == token and row['parameter_count'] == 0 and row['parameters'] == []
        assert row['method_flags'] & 0x10 == 0 and row['return_type'] == 'System.Void'
        assert row['prefix16'] == prefix and row['native_abi'] == 'void(void*,const MethodInfo*)'
    old = before_phone_subtitles(ios)
    del old['aliases']['mp4_director_play']
    assert old['hook_names'].pop() == 'mp4_director_play'
    old['gateway_region']['bytes'] -= 32
    old['slot_region']['bytes'] -= 8
    del old['aliases'][alias]
    assert old['hook_names'].pop() == alias
    old['gateway_region']['bytes'] -= 32
    old['slot_region']['bytes'] -= 8
    assert hashlib.sha256((json.dumps(old, indent=2) + '\n').encode()).hexdigest() == 'd2583d6758cfe6d22d75d16908fdb4380f8b125d805befc1120686e8ec15fda5'
    assert len(old['hook_names']) == 173
    for index, name in enumerate(old['hook_names']):
        row = plan['entries'][name]
        assert row['gateway'] == old['gateway_region']['rva'] + 32 * index
        assert row['slot'] == old['slot_region']['rva'] + 8 * index
        assert row['original16'] == old['aliases'][name]['prefix16']
    header = header_before_phone_subtitles(plan)
    header = re.sub(r'^inline constexpr Entry mp4_director_play\{[^\n]+\};\n', '', header, flags=re.M)
    header = header.replace('    mp4_director_play,\n', '')
    header = re.sub(r'^inline constexpr Entry '+alias+r'\{[^\n]+\};\n', '', header, flags=re.M)
    header = header.replace('    '+alias+',\n', '')
    assert hashlib.sha256(header.encode()).hexdigest() == 'e3cd2f70e70f68716fafb5a96e37a1098a924233c4620f1234eb1b655cc63739'


def test_director_play_appends_exact_zero_argument_gateway_preserving_previous_174():
    import json
    ios, plan = p.load_profile(), p.make_plan()
    android = json.loads((p.PROFILE.parent.parent / 'native/profile.json').read_text())
    alias = 'mp4_director_play'
    for profile, rva, mid, slot, prefix in (
        (android, '0x8fb3178', 221844, '0xa026d18', 'fe0f1ef8f44f01a9348600f0811a43f9'),
        (ios, 0x789cee0, 222546, 0xa790ca8, 'f44fbea9fd7b01a9fd430091138401b0'),
    ):
        row = profile['aliases'][alias]
        assert row['name'] == 'UnityEngine.Playables.PlayableDirector.Play'
        assert (row['rva'], row['metadata_method_index'], row['registration_pointer_slot_rva']) == (rva, mid, slot)
        assert row['token_row'] == 23 and row['parameter_count'] == 0 and row['parameters'] == []
        assert row['method_flags'] & 0x10 == 0 and row['return_type'] == 'System.Void'
        assert row['prefix16'] == prefix and row['native_abi'] == 'void(void*,const MethodInfo*)'
    old = before_phone_subtitles(ios)
    del old['aliases'][alias]
    assert old['hook_names'].pop() == alias
    old['gateway_region']['bytes'] -= 32
    old['slot_region']['bytes'] -= 8
    assert hashlib.sha256((json.dumps(old, indent=2) + '\n').encode()).hexdigest() == '0c84cd84045395d2585c390e45a62a84adf668e46fbe393870030be41d45cda4'
    assert len(old['hook_names']) == 174
    for index, name in enumerate(old['hook_names']):
        row = plan['entries'][name]
        assert row['gateway'] == old['gateway_region']['rva'] + 32 * index
        assert row['slot'] == old['slot_region']['rva'] + 8 * index
        assert row['original16'] == old['aliases'][name]['prefix16']
    header = header_before_phone_subtitles(plan)
    header = re.sub(r'^inline constexpr Entry '+alias+r'\{[^\n]+\};\n', '', header, flags=re.M)
    header = header.replace('    '+alias+',\n', '')
    assert hashlib.sha256(header.encode()).hexdigest() == 'a99c02b5560cc5f3423579271b8976434500fc9f26a28ba6628aeeebd75b0c89'


def test_photo_and_label_gateways_follow_and_leave_every_earlier_one_alone():
    """The code, address, slot and entry branch of the first 178 gateways, those of the MV export included."""
    import json
    plan = p.make_plan()
    assert tuple(plan['hook_names'][178:182]) == PHOTO_LABEL_APPENDED
    earlier = [(name, plan['entries'][name]) for name in plan['hook_names'][:178]]
    assert hashlib.sha256(json.dumps(earlier).encode()).hexdigest() == '5a8fcd7f78028ee9785d0f3409085d8b0c0f2b89f7ec5c84d355db85dae3eb2d'
    first = p.load_profile()['gateway_region']['rva']
    assert [plan['entries'][name]['gateway'] for name in PHOTO_LABEL_APPENDED] == [first + 32 * index for index in range(178, 182)]


def test_same_idol_gateways_follow_and_leave_every_earlier_one_alone():
    import json
    plan = p.make_plan()
    assert tuple(plan['hook_names'][182:]) == SAME_IDOL_APPENDED + GUEST_APPENDED + ACTOR_APPENDED + PANORAMA_APPENDED + PANORAMA_MP4_APPENDED + INLINED_APPENDED
    earlier = [(name, plan['entries'][name]) for name in plan['hook_names'][:182]]
    assert hashlib.sha256(json.dumps(earlier).encode()).hexdigest() == '04443857bea074116d68b91b0948aabcd86b62b62297ae194455f01a198ef80d'
    first = p.load_profile()['gateway_region']['rva']
    assert [plan['entries'][name]['gateway'] for name in SAME_IDOL_APPENDED] == [first + 32 * index for index in range(182, 192)]
    # The setter is called and has no gateway.
    assert 'same_idol_set_index' in p.load_profile()['aliases'] and 'same_idol_set_index' not in plan['entries']


@pytest.mark.parametrize('installed', [True, False])
@pytest.mark.parametrize('name', PHOTO_LABEL_APPENDED + SAME_IDOL_APPENDED + GUEST_APPENDED + ACTOR_APPENDED + PANORAMA_APPENDED
                         # The end of a 360 LIVE first loads its player, like that of the ordinary MV.
                         + PANORAMA_MP4_APPENDED[:2] + PANORAMA_MP4_APPENDED[3:] + INLINED_APPENDED)
def test_optional_gateways_keep_every_argument_and_the_result_address(name, installed):
    """Execute the packaged branch to the hook, and the original's own start while the slot is empty."""
    unicorn = pytest.importorskip('unicorn')
    from unicorn import arm64_const as r
    entry, handler, stack = p.make_plan()['entries'][name], 0x10001000, 0x10010000
    machine = unicorn.Uc(unicorn.UC_ARCH_ARM64, unicorn.UC_MODE_ARM)
    machine.ctl_set_tcg_buffer_size(16 * 1024 * 1024)
    for page in {entry[key] & ~4095 for key in ('rva', 'gateway', 'slot')} | {handler, stack}:
        machine.mem_map(page, 4096)
    machine.mem_write(entry['rva'], bytes.fromhex(entry['patched_entry']))
    machine.mem_write(entry['gateway'], bytes.fromhex(entry['gateway_hex']))
    machine.mem_write(entry['slot'], struct.pack('<Q', handler if installed else 0))
    pointers = {index: 0x22334400 + index * 0x100 for index in range(31) if index != 16}  # x8: where a task is returned
    vectors = {index: (0x1234567812345678 << 64) | 0x3f400000 + index for index in range(16)}
    for index, value in pointers.items():
        machine.reg_write(getattr(r, f'UC_ARM64_REG_X{index}'), value)
    for index, value in vectors.items():
        machine.reg_write(getattr(r, f'UC_ARM64_REG_Q{index}'), value)
    machine.reg_write(r.UC_ARM64_REG_SP, stack + 4096)
    target, trace = handler if installed else entry['rva'] + 4, []

    def observe(current, pc, _size, _data):
        trace.append(pc)
        if pc == target:
            current.emu_stop()
    machine.hook_add(unicorn.UC_HOOK_CODE, observe)
    machine.emu_start(entry['rva'], 0, count=20)
    assert trace[-1] == target and trace.count(entry['original_callable']) == (not installed)
    for index, value in pointers.items():
        assert machine.reg_read(getattr(r, f'UC_ARM64_REG_X{index}')) == value, index
    for index, value in vectors.items():
        assert machine.reg_read(getattr(r, f'UC_ARM64_REG_Q{index}')) == value, index
    # The displaced first instruction of each original reserves its own stack frame.
    frames = {'label_layout': 0x70, 'photo_upload': 0xf0, 'photo_download_url': 0xa0, 'resource_can_reach': 0x30,
              'same_idol_live_initialize': 0x80, 'same_idol_tile_click': 0x60, 'same_idol_place_reset': 0xa0, 'same_idol_sheet_button': 0x80, 'same_idol_all_reset': 0xa0,
              'same_idol_song': 0xa0, 'same_idol_row': 0x40, 'same_idol_replace': 0x30,
              'same_idol_change': 0x30, 'same_idol_actor': 0x20,
              'guest_collection_new': 0x30, 'guest_tile_new': 0x40, 'guest_voice_wait': 0x10, 'guest_panorama_list': 0x40,
              'guest_panorama_tile': 0x40, 'guest_panorama_voice': 0x10, 'mp4_actor_solis_late': 0x30,
              'panorama_open': 0x20, 'panorama_click': 0x60, 'panorama_reset': 0x90, 'panorama_reset_all': 0xa0, 'panorama_figure': 0xb0,
              'panorama_row': 0x40, 'panorama_change': 0x10, 'panorama_actor': 0x30,
              'mp4_panorama_initialize': 0x90, 'mp4_panorama_player_initialize': 0xa0,
              'mp4_panorama_is_end': 0x40,
              'mp4_inlined_camera_end': 0x30, 'mp4_inlined_panorama_open': 0x90, 'mp4_inlined_live_end': 0x60}
    assert machine.reg_read(r.UC_ARM64_REG_SP) == stack + 4096 - (0 if installed else frames[name])
