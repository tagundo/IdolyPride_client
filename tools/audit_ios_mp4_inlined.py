#!/usr/bin/env python3
"""Derive the places where the iOS client really calls three functions that the MP4 export observes.

The compiler of the iOS client merged them into their callers: the function is still in the file, but
nothing calls it, so a gateway at its entry stays silent. The Android client calls all three. These
gateways follow what the iOS callers do call: the function around the first one, and the first step of
the other two async methods. This run also proves that the merged entries have no caller, and that the
new ones do, by reading every direct branch of the original code.
"""
from __future__ import annotations

import struct

import audit_phone_subtitles as pins

need = pins.need
STEP = "void(StateMachine*,const MethodInfo*)"
PANORAMA = "Solis.Photography.Photography360LiveControlPresenter"
LIVE = "Solis.OutGame.LivePlayerScreenPresenter"
METHODS = {
    "mp4_inlined_camera_end": ("UnityEngine.Rendering.RenderPipeline", "EndCameraRendering", (
        "UnityEngine.Rendering.ScriptableRenderContext", "UnityEngine.Camera"),
        "void(ScriptableRenderContext8,void*,const MethodInfo*)"),
    "mp4_inlined_panorama_open": (PANORAMA + "/<InitializeAsync>d__41", "MoveNext", (), STEP),
    "mp4_inlined_live_end": (LIVE + "/<EndAsync>d__13", "MoveNext", (), STEP),
}
# The entry that has no caller left, for each of the above.
MERGED = {
    "mp4_inlined_camera_end": ("UnityEngine.Rendering.RenderPipelineManager", "EndCameraRendering",
                               METHODS["mp4_inlined_camera_end"][2]),
    "mp4_inlined_panorama_open": (PANORAMA, "InitializeAsync", (
        "Solis.Photography.Data.IPhotographyTransition", "Solis.Photography.PhotographyCaptureController",
        "System.Threading.CancellationToken")),
    "mp4_inlined_live_end": (LIVE, "EndAsync", ("System.Threading.CancellationToken",)),
}
HOOKS = tuple(METHODS)
# The steps get the plain value, which starts 16 bytes later than a boxed one.
BOXED = 16
FIELDS = {"step_state": "<>1__state", "step_owner": "<>4__this"}


def branch_targets(original):
    """Every B and BL of the code segment as {target: number of them}."""
    start, end, offset = original.segments[0]
    found = {}
    for at, (word,) in enumerate(struct.iter_unpack("<I", original.b[offset:offset + end - start])):
        if word & 0x7c000000 == 0x14000000:
            delta = word & 0x3ffffff
            target = start + 4 * (at + (delta - (1 << 26) if delta & 1 << 25 else delta))
            found[target] = found.get(target, 0) + 1
    return found


def derive(original, platform):
    if platform == "android":
        return {}, {}
    rows = pins.method_rows(original, platform, METHODS)
    offsets = {}
    for alias in HOOKS[1:]:
        fields = original.fields(METHODS[alias][0])
        found = {name: fields[field]["offset"] - BOXED for name, field in FIELDS.items()}
        need(not offsets or offsets == found, "step_layouts_differ")
        offsets = found
    calls = branch_targets(original)
    for alias, (owner, name, types) in MERGED.items():
        entry = pins._row(original, original.method(owner, name, len(types), types), "", platform)["rva"]
        need(not calls.get(entry), "entry_has_callers:" + alias)
        need(calls.get(rows[alias]["rva"], 0) > 0, "replacement_has_no_caller:" + alias)
    return rows, {"mp4_inlined": {
        "schema": 1, "scope": "Calls that the iOS compiler merged into their callers, for the MP4 export",
        "field_offsets": offsets, "original_calls_forwarded_once": True, "runtime_verified": False}}


def main(argv=None):
    pins.run(__doc__, derive, argv, hooks=HOOKS, prefixes=("mp4_inlined_",))


if __name__ == "__main__":
    main()
