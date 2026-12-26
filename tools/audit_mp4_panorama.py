#!/usr/bin/env python3
"""Derive the pins of the MP4 export of a 360 LIVE from the original 6.1.1 clients.

A 360 LIVE has its own presenter and its own player beside those of an ordinary Photography MV.
Four hooks tell the export when one opens and ends, and keep its scene until the last picture. The other pins read and set its camera; the
run proves every object offset that the bridge uses for that in both clients.
"""
from __future__ import annotations

import re

import audit_phone_subtitles as pins

need = pins.need
HEADER = pins.ROOT / "client-presentation/native/mp4_panorama.hpp"
CONTROL = "Solis.Photography.Photography360LiveControlPresenter"
PLAYER = "Solis.Common.Photography.Photography360Live3DPresenter"
CAMERA = "Solis.Photography.Photography360LiveCamera"
DOLLY = "Solis.Photography.Photography360LiveDollyCamera"
SWITCH = "Solis.Common.Live.SwitchPanoramaLiveCamera"
SWITCHER = "Solis.Common.Live.PanoramaLiveCameraSwitcher"
TASK = "UniTask(void*,void*,void*,void*,const MethodInfo*)"
INDEX = "void(void*,int32_t,const MethodInfo*)"
VECTOR = "UnityEngine.Vector3"
METHODS = {
    "mp4_panorama_initialize": (CONTROL, "InitializeAsync", (
        "Solis.Photography.Data.IPhotographyTransition", "Solis.Photography.PhotographyCaptureController",
        "System.Threading.CancellationToken"), TASK),
    "mp4_panorama_player_initialize": (PLAYER, "InitializeAsync", (
        "Solis.Common.Photography.PhotographyLiveData", "System.String", "System.Threading.CancellationToken"), TASK),
    "mp4_panorama_end": (CONTROL, "End", (), pins.SELF),
    # The original leaves the scene a tenth of a second before the song's end.
    "mp4_panorama_is_end": (PLAYER, "IsEndTimeline", (), "bool(void*,const MethodInfo*)"),
    "mp4_panorama_set_mode": (CONTROL, "SetCurrentCameraMode", ("Solis.Common.Proto.PanoramaCameraType",), INDEX),
    # What the original does when its owner taps an idol.
    "mp4_panorama_set_target": (CONTROL, "<SetEvent>b__48_2", ("System.Int32",), INDEX),
    "mp4_panorama_gyro_off": (CONTROL, "SetGyroOff", (), pins.SELF),
    "mp4_panorama_set_camera": (CAMERA, "SetCurrentCamera", (SWITCHER, "System.Int32"),
                                "void(void*,void*,int32_t,const MethodInfo*)"),
    "mp4_panorama_dolly_place": (SWITCH, "SetTrackedDollyPosition", ("System.Single",),
                                 "void(void*,float,const MethodInfo*)"),
    "mp4_panorama_angles": ("UnityEngine.Transform", "get_localEulerAngles", (), "Vector3(void*,const MethodInfo*)"),
    "mp4_panorama_set_angles": ("UnityEngine.Transform", "set_localEulerAngles", (VECTOR,),
                                "void(void*,Vector3,const MethodInfo*)"),
}
HOOKS = ("mp4_panorama_initialize", "mp4_panorama_player_initialize", "mp4_panorama_end", "mp4_panorama_is_end")
FIELDS = {
    "control_player": (CONTROL, "_livePresenter"), "control_camera": (CONTROL, "<CurrentCamera>k__BackingField"),
    "control_transition": (CONTROL, "<TransitionData>k__BackingField"), "control_initialized": (CONTROL, "_isInitialized"),
    "player_switcher": (PLAYER, "<PanoramaLiveCameraSwitcher>k__BackingField"),
    "camera_switches": (CAMERA, "_panoramaLiveCameras"), "camera_index": (CAMERA, "_currentCameraIndex"),
    "camera_target": (CAMERA, "_currentTargetIndex"), "dolly_places": (DOLLY, "_dollyPositions"),
    "dolly_rail": (DOLLY, "_trackedDolly"), "rail_offset": ("Cinemachine.CinemachineTrackedDolly", "m_PathOffset"),
}


def header_offsets(text):
    return {name: int(value, 16) for name, value in re.findall(r"^    size_t (\w+)=(0x[0-9a-f]+);", text, re.M)}


def derive(original, platform):
    offsets = header_offsets(HEADER.read_text())
    need(set(offsets) == set(FIELDS), "header_offset_unproven")
    for name, (owner, field) in FIELDS.items():
        need(original.fields(owner)[field]["offset"] == offsets[name], platform + "_field_offset_differs:" + name)
    return pins.method_rows(original, platform, METHODS), {"mp4_panorama": {
        "schema": 1, "scope": "Selection, camera and end of a 360 LIVE for the MP4 export",
        "field_offsets": offsets, "original_calls_forwarded_once": True, "runtime_verified": False}}


def main(argv=None):
    pins.run(__doc__, derive, argv, hooks=HOOKS, prefixes=("mp4_panorama_",))


if __name__ == "__main__":
    main()
