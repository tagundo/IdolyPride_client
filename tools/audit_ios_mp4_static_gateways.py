#!/usr/bin/env python3
"""Audit all appended iOS scene gateways against whole pinned original inputs.

Only small derived evidence is written. Neither original executable nor a
patched executable is published. This does not execute an iOS application.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from idoly_local import ios_presentation as p
from idoly_local.native_bootstrap import patch_native
from audit_mp4_ios_game import Original

OLD_PROFILE_SHA256 = '09c3106f3aef9f04ca6464b224455cb5a5ffa27ab8ded24d182a65c891242cdc'
PHONE_HOOKS = ('phone_talk_step', 'phone_view_frame', 'phone_view_finish')
PHOTO_LABEL_HOOKS = ('label_layout', 'photo_upload', 'photo_download_url', 'resource_can_reach')
SAME_IDOL_HOOKS = ('same_idol_live_initialize', 'same_idol_tile_click', 'same_idol_place_reset', 'same_idol_sheet_button',
                   'same_idol_all_reset', 'same_idol_song', 'same_idol_row', 'same_idol_replace',
                   'same_idol_change', 'same_idol_actor')
GUEST_HOOKS = ('guest_collection_new', 'guest_tile_new', 'guest_voice_wait', 'guest_panorama_list', 'guest_panorama_tile',
                  'guest_panorama_voice')
PANORAMA_HOOKS = ('panorama_open', 'panorama_click', 'panorama_reset', 'panorama_reset_all',
                  'panorama_figure', 'panorama_row', 'panorama_change', 'panorama_actor')
ACTOR_HOOKS = ('mp4_actor_solis_late',)
PANORAMA_MP4_HOOKS = ('mp4_panorama_initialize', 'mp4_panorama_player_initialize', 'mp4_panorama_end',
                      'mp4_panorama_is_end')
INLINED_HOOKS = ('mp4_inlined_camera_end', 'mp4_inlined_panorama_open', 'mp4_inlined_live_end')
# What a step added besides its gateways: calls without a gateway, and sections.
OTHER_ADDITIONS = {INLINED_HOOKS: (('mp4_inlined_',), ('mp4_inlined',)),
                   PANORAMA_MP4_HOOKS: (('mp4_panorama_',), ('mp4_panorama',)),
                   PANORAMA_HOOKS: (('panorama_',), ('panorama_pick',)),
                   GUEST_HOOKS: (('guest_',), ('guest_tiles',)),
                   SAME_IDOL_HOOKS: (('same_idol_',), ('same_idol_pick',)),
                   PHOTO_LABEL_HOOKS: (('label_',), ('korean_labels', 'photo_pictures', 'local_resource_reachability')),
                   PHONE_HOOKS: (('phone_',), ('phone_subtitles',))}
# Every later addition, newest first: its trailing gateways, then the hook count
# and the whole SHA-256 of the profile before it.
PREDECESSORS = (
    (INLINED_HOOKS, 211, '224c0b8e90393b1d74b0df9dfdc499063718d94941792ad86ffbd56e56ce3c27'),
    (PANORAMA_MP4_HOOKS, 207, 'dfc17b18910a619e040256280431a5d9160b4453f5b899827e4485fe2bced29e'),
    (PANORAMA_HOOKS, 199, '7afbd3a1c2ad7b4f57e6ce26d2e3d7afe43fe59837df8d4dbe4a6c9525e07119'),
    (ACTOR_HOOKS, 198, 'cb6a086363d2ca5c8fb684cc0ea13fb39fec9e469f0ac71562faba603798deaf'),
    (GUEST_HOOKS, 192, 'f03f5ba1dd2e0534a108b0dd78450023a166edd4ff5986b6427f1e4df37310fd'),
    (SAME_IDOL_HOOKS, 182, '1374c50c962120b8590de6d27de2b9af65adfaa02fcf9cee0ddbafd37a0b5bda'),
    (PHOTO_LABEL_HOOKS, 178, '75bcb99569f6d85357abb55f59ec9408a5bee46d86436e9ae6bd462eb2c85c1d'),
    (PHONE_HOOKS, 175, '720032331d9300b003993d98d0fc1678ef309772072f0c33a9c8b4f493779dc7'),
    (('mp4_director_play',), 174, '0c84cd84045395d2585c390e45a62a84adf668e46fbe393870030be41d45cda4'),
    (('mp4_reset_actor_model',), 173, 'd2583d6758cfe6d22d75d16908fdb4380f8b125d805befc1120686e8ec15fda5'),
    (('mp4_timeline_play',), 172, '9ca80b8802e138e30047cace2d0ce44ef5e452c2a1a23ffebfc768eeaf96186d'),
    (('mp4_video_behaviour_play',), 171, '53df619e3bdba53f3e2c9149504d3b21180698667f5cbe50b2cca2a10e050d74'))


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def preserved_ranges(before, after, entries):
    ranges = []
    for row in entries.values():
        ranges += [(row['rva'], row['rva'] + 4),
                   (row['gateway'], row['gateway'] + len(bytes.fromhex(row['gateway_hex'])))]
        if 'relay_in' in row:
            ranges += [(row['relay_in'], row['relay_in'] + 4),
                       (row['relay_out'], row['relay_out'] + 4)]
    cursor, compared = 0, 0
    left, right = memoryview(before), memoryview(after)
    for lo, hi in sorted(ranges):
        assert cursor <= lo < hi <= len(before), 'overlapping_or_invalid_write'
        assert left[cursor:lo] == right[cursor:lo], 'unrelated_native_bytes_changed'
        compared += lo - cursor
        cursor = hi
    assert left[cursor:] == right[cursor:], 'unrelated_native_tail_changed'
    return compared + len(before) - cursor


def profile_digest(profile):
    return digest((json.dumps(profile, indent=2) + '\n').encode())


def without_hooks(profile, names):
    """Copy a profile without these gateways, their slots and their aliases."""
    older = json.loads(json.dumps(profile))
    for name in names:
        del older['aliases'][name]
        older['hook_names'].remove(name)
    older['gateway_region']['bytes'] -= len(names) * 32
    older['slot_region']['bytes'] -= len(names) * 8
    return older


def audit_profile(profile, plan):
    """Pin the complete predecessor chain and return its added gateways.

    This part needs no original client. Each addition is trailing gateways, so
    every earlier gateway keeps its place, not only those of the 56-hook base.
    """
    previous, added = profile, []
    for names, hooks, expected in PREDECESSORS:
        assert tuple(previous['hook_names'][-len(names):]) == names
        previous = without_hooks(previous, names)
        prefixes, sections = OTHER_ADDITIONS.get(names, ((), ()))
        previous['aliases'] = {name: row for name, row in previous['aliases'].items()
                               if not name.startswith(prefixes)}
        for name in sections:
            del previous[name]
        assert profile_digest(previous) == expected
        assert len(previous['hook_names']) == hooks
        for index, name in enumerate(previous['hook_names']):
            entry = plan['entries'][name]
            assert entry['gateway'] == previous['gateway_region']['rva'] + 32 * index
            assert entry['slot'] == previous['slot_region']['rva'] + 8 * index
            assert entry['original16'] == previous['aliases'][name]['prefix16']
        added += names
    from audit_mp4_scene_aliases import SELECTIONS, DERIVED_ALIASES, NATIVE_IOS_ALIASES
    appended = ('mp4_native_time', 'mp4_brain_update', 'mp4_shader_set', 'mp4_shader_reset', 'mp4_actor_process',
                'mp4_actor_burst', 'mp4_fixed_loop_condition', *SELECTIONS, *DERIVED_ALIASES, *NATIVE_IOS_ALIASES)
    assert len(appended) == len(set(appended)), 'duplicate_appended_gateway_role'
    old = without_hooks(previous, [name for name in appended if name not in added])
    del old['native_relay_region']
    del old['native_extra_relay_regions']
    assert profile_digest(old) == OLD_PROFILE_SHA256
    return added


def audit(native_path, metadata_path):
    native, metadata = Path(native_path).read_bytes(), Path(metadata_path).read_bytes()
    original = Original(metadata, native)  # Whole SHA + metadata version + registrations.
    profile, plan = p.load_profile(), p.make_plan()
    for name in audit_profile(profile, plan):
        cave_offset = original.offset(plan['entries'][name]['gateway'])
        assert native[cave_offset:cave_offset + 32] == bytes(32)
    clock = json.loads((ROOT / 'client-presentation/native/mp4_engine_clock_profile.json').read_text())['platforms']['ios']
    update = clock['bindings']['update']
    address, body = int(update['rva'], 16), bytes.fromhex(update['body'])
    assert clock['source']['native_sha256'] == digest(native)
    assert native[original.offset(address):original.offset(address) + len(body)] == body
    assert profile['aliases']['mp4_native_time']['rva'] == address
    assert profile['aliases']['mp4_native_time']['prefix16'] == body[:16].hex()
    assert profile['aliases']['mp4_native_time']['registration_pointer_slot_rva'] is None
    brain = original.method('Cinemachine.CinemachineBrain', 'ManualUpdate', 0)
    brain_row = profile['aliases']['mp4_brain_update']
    tid = original.type_id(brain['type'])
    method = struct.unpack_from('<7I4H', metadata, original.h[12] + brain['metadata_method_index'] * 36)
    assert brain_row == {
        'name': brain['type'] + '.' + brain['name'], 'module': brain['module'],
        'type_definition_index': tid, 'metadata_method_index': brain['metadata_method_index'],
        'token_row': brain['token_row'], 'rva': int(brain['rva'], 16),
        'return_type_index': method[2], 'parameters': [], 'parameter_count': 0,
        'method_flags': method[7], 'return_type': brain['return'],
        'registration_pointer_slot_rva': int(brain['registration_pointer_slot'], 16),
        'prefix16': brain['prefix']}
    from audit_mp4_scene_aliases import derive,SELECTIONS,DERIVED_ALIASES
    for alias in (*SELECTIONS,*DERIVED_ALIASES):assert profile['aliases'][alias]==derive(original,'ios',alias)
    from audit_mp4_world import build as world_profile
    world=world_profile(Path(native_path).parent,'ios')
    fixed=world['native']['fixed_condition'];row=profile['aliases']['mp4_fixed_loop_condition']
    assert row['rva']==int(fixed['rva'],16) and row['prefix16']==fixed['prefix']
    assert row['native_abi']=='bool(void)' and row['registration_pointer_slot_rva'] is None
    assert (ROOT / 'client-presentation/ios/ios_profile.hpp').read_bytes() == p.render_header(plan)
    p._validate_native_relay(native, profile)
    patched, original_report = p.patch_presentation(native, plan)
    unchanged_original = preserved_ranges(native, patched, plan['entries'])
    del patched
    bootstrap, bootstrap_report = patch_native(native, 'ios', mutable_output=True)
    assert type(bootstrap) is bytearray and digest(bootstrap) == p.BOOTSTRAP_SHA256
    p._validate_native_relay(bootstrap, profile)
    # Keep one original snapshot for exact unrelated-byte comparison; use the
    # in-place path required by the memory-bounded IPA packager.
    bootstrap_before = bytes(bootstrap)
    output, composed_report = p.patch_presentation(bootstrap, plan,
        bootstrap_report=bootstrap_report, in_place=True)
    assert output is bootstrap
    unchanged_bootstrap = preserved_ranges(bootstrap_before, output, plan['entries'])
    return {
        'schema': 1, 'source_native_sha256': digest(native),
        'source_metadata_sha256': digest(metadata), 'native_bytes': len(native),
        'profile_sha256': p.PROFILE_SHA256, 'header_sha256': plan['profile_header_sha256'],
        'old_profile_sha256_unchanged': OLD_PROFILE_SHA256,
        'aliases': len(profile['aliases']), 'hooks': len(plan['entries']),
        'original_native_update_body_bytes': len(body),
        'original_native_update_body_sha256': digest(body),
        'native_update_abi': clock['native_abi'],
        'brain_original_metadata_method_index': brain['metadata_method_index'],
        'native_time_gateway': plan['entries']['mp4_native_time'],
        'brain_update_gateway': plan['entries']['mp4_brain_update'],
        'original_patch': original_report, 'bootstrap_composition': composed_report,
        'unrelated_original_bytes_preserved': unchanged_original,
        'unrelated_bootstrap_bytes_preserved': unchanged_bootstrap,
        'original_and_bootstrap_rx_relay_gap_zero': True,
        'all_previous_56_gateway_mappings_unchanged': True,
        'all_previous_171_gateway_mappings_unchanged': True,
        'all_previous_172_gateway_mappings_unchanged': True,
        'all_previous_173_gateway_mappings_unchanged': True,
        'all_previous_174_gateway_mappings_unchanged': True,
        'all_previous_175_gateway_mappings_unchanged': True,
        'all_previous_178_gateway_mappings_unchanged': True,
        'all_previous_182_gateway_mappings_unchanged': True,
        'new_video_behaviour_gateway_original_32_bytes_zero': True,
        'new_timeline_play_gateway_original_32_bytes_zero': True,
        'new_reset_actor_model_gateway_original_32_bytes_zero': True,
        'new_director_play_gateway_original_32_bytes_zero': True,
        'new_phone_gateways_original_96_bytes_zero': True,
        'new_photo_and_label_gateways_original_128_bytes_zero': True,
        'new_same_idol_gateways_original_320_bytes_zero': True,
        'patched_executables_published': False, 'runtime_device_verified': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', required=True, type=Path)
    parser.add_argument('--metadata', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    report = audit(args.native, args.metadata)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, indent=2)
        stream.write('\n')
    print(json.dumps({'output_sha256': digest(args.output.read_bytes()),
                      'aliases': report['aliases'], 'hooks': report['hooks']}))


if __name__ == '__main__':
    main()
