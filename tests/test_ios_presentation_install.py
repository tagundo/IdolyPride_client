"""Execute the shipping static install body with explicit loader/cert models.

The exact Mach-O/gateway verifier has its own byte-level tests. This fixture
tests the install coordinator and original-before-publication order; it does
not claim device execution, ABI validation, or MP4 export readiness.
"""
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT=Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def installer(tmp_path_factory):
    cc=shutil.which("g++") or shutil.which("clang++")
    if not cc:
        pytest.skip("C++ compiler required")
    source=(ROOT/"client-presentation/ios/static_install.hpp").read_text()
    body=source[source.index("void *install(void *) {"):]
    rows=[row for row in re.findall(r"HOOK\((\w+),\s*([\w:]+),\s*([\w:]+)\)",body) if row[0]!="entry"]
    assert len(rows)>100 and len({row[0] for row in rows})==len(rows)
    assert len({row[2]for row in rows})==len(rows)
    assert [row[0]for row in rows[-36:]]==["label_layout","photo_upload","photo_download_url","resource_can_reach",
        "same_idol_live_initialize","same_idol_tile_click","same_idol_place_reset","same_idol_sheet_button","same_idol_all_reset",
        "same_idol_song","same_idol_row","same_idol_replace","same_idol_change","same_idol_actor",
        "guest_collection_new","guest_tile_new","guest_voice_wait","guest_panorama_list","guest_panorama_tile","guest_panorama_voice","mp4_actor_solis_late",
        "panorama_open","panorama_click","panorama_reset","panorama_reset_all","panorama_figure","panorama_row","panorama_change","panorama_actor",
        "mp4_panorama_initialize","mp4_panorama_player_initialize","mp4_panorama_end","mp4_panorama_is_end",
        "mp4_inlined_camera_end","mp4_inlined_panorama_open","mp4_inlined_live_end"]
    pins="\n".join(f'Entry {name}{{"{name}",0,0}};'for name,_,_ in rows)
    declarations=[]
    for _,hook,original in rows:
        namespace=hook.rsplit("::",1)[0] if "::" in hook else ""
        assert (original.rsplit("::",1)[0] if "::"in original else "")==namespace
        h,o=hook.rsplit("::",1)[-1],original.rsplit("::",1)[-1]
        declaration=f'void *{o}=nullptr;void {h}(){{model_forward(&{o});}}'
        declarations.append(f'namespace {namespace}{{{declaration}}}'if namespace else declaration)
    model=(ROOT/"tests/fixtures/ios_presentation_install.cpp.inc").read_text()
    model=model.replace("// PIN_ENTRIES",pins).replace("// HOOK_DECLARATIONS","\n".join(declarations))
    model=model.replace("// ENTRY_POINTERS",",".join("&pin::"+row[0]for row in rows))
    model=model.replace("// ORIGINAL_POINTERS",",".join("&"+row[2]for row in rows))
    model=model.replace("// ACTUAL_INSTALL",body)
    folder=tmp_path_factory.mktemp("ios-static-install")
    path,binary=folder/"install.cpp",folder/"install"
    path.write_text(model)
    result=subprocess.run([cc,"-std=c++17","-Wall","-Wextra","-Werror","-Wno-misleading-indentation",
        "-O1","-g","-fsanitize=address,undefined","-fno-omit-frame-pointer","-fno-pie","-no-pie","-pthread",
        str(path),"-o",str(binary)],capture_output=True,text=True,timeout=60)
    assert result.returncode==0,result.stdout+result.stderr
    return binary


@pytest.mark.parametrize("mode",[
    "normal","native_source","fixed_source","animation_source","api_source","clock_install","fixed_install",
    "scene_frontends","scene_origin","native7","capture","audio","queue",
    "late_image","primary_image","helper_rotation","helper_preview","helper_fallback","helper_list","helper_sound",
    "gateway_first","gateway_middle","gateway_last","slot_first","slot_middle","slot_last",
    "label_rejected","label_unready","label_gateway","photo_rejected","photo_unready","photo_slot",
    "download_rejected","pick_rejected","pick_gateway","pick_slot","guest_rejected","guest_slot","actor_rejected","actor_gateway","panorama_rejected","panorama_slot","export_rejected","export_slot","merged_rejected","merged_gateway","all_extras_rejected",
])
def test_static_install_preserves_primary_without_forging_export_certificate(installer,mode):
    result=subprocess.run([str(installer),mode],capture_output=True,text=True,timeout=10)
    assert result.returncode==0,result.stdout+result.stderr
