#!/usr/bin/env python3
"""Prove what ``live_view.hpp`` takes for granted in the original 6.1.1 clients.

Shares the options of ``audit_phone_subtitles.py``. Nothing is hooked for it, so neither platform gets a
row in its profile. The header keeps the place, size and first bytes of the two functions whose calls are
told apart by where they come from. This run compares them with both clients, and reads every direct
branch of the original code to show that

- the director of a live and of an MV is started inside ``live_play`` only, and the ones of photography and
  360 LIVE through the timeline;
- the outline asks for the angle inside ``outline``;
- nobody but Cinemachine, and things that are not the camera of a live, writes the angle of a camera.
"""
from __future__ import annotations

import bisect
import re
import struct

import audit_phone_subtitles as pins

need = pins.need
HEADER = pins.ROOT / "client-presentation/native/live_view.hpp"
LIVE, TIMELINE = "Solis.Common.Live.SolisLivePlayerBase", "VL.Timeline.VLTimelineController"
DIRECTOR, CAMERA, BRAIN = "UnityEngine.Playables.PlayableDirector", "UnityEngine.Camera", "Cinemachine.CinemachineBrain"
PINNED = {"live_play": (LIVE, "Play", ()), "outline": ("VL.VLOutline", "UpdateOutlineParameter", (CAMERA,))}
CALLED = {
    "director_play": (DIRECTOR, "Play", ()), "timeline_play": (TIMELINE, "Play", ()),
    "fov_get": (CAMERA, "get_fieldOfView", ()), "fov_set": (CAMERA, "set_fieldOfView", ("System.Single",)),
    "focal_set": (CAMERA, "set_focalLength", ("System.Single",)),
    "push": (BRAIN, "PushStateToUnityCamera", ("Cinemachine.CameraState",)),
    "process": (BRAIN, "ProcessActiveCamera", ("System.Single",)), "update": (BRAIN, "ManualUpdate", ()),
}
# The two steps that start the live of photography and of 360 LIVE.
STEPS = ("Solis.Common.Photography.PhotographyLive3DPresenter/<PlayAsync>d__8",
         "Solis.Common.Photography.Photography360Live3DPresenter/<PlayAsync>d__27")
# Who else writes an angle. None of them is the camera that Cinemachine moves.
OTHERS = {"DG.Tweening.ShortcutExtensions/<>c__DisplayClass3_0", ".ProFlareBatch", "VLB.DynamicOcclusionDepthBuffer",
          "Solis.Common.CanvasRT.CanvasRenderTexture", "UnityEngine.Rendering.Universal.UniversalRenderPipeline",
          "VL.ModelChecker.VLModelCheckerCameraPreview"}
PIN = re.compile(r'inline constexpr Pin (\w+)\{"([^"]+)", (0x[0-9a-f]+)u, (0x[0-9a-f]+)u, \{([^}]+)\}\};')


def header_pins(text, platform):
    """The pins of one platform: the iOS ones stand before the ``#else``."""
    ios, android = text.split("#ifdef IDOLY_DARWIN_BRIDGE\ninline", 1)[1].split("#endif", 1)[0].split("#else")
    return {name: (title, int(rva, 16), int(size, 16), bytes(int(value, 16) for value in raw.split(",")).hex())
            for name, title, rva, size, raw in PIN.findall("inline" + ios if platform == "ios" else android)}


class Code:
    """Every method of the client in order, and who branches to a few of them."""

    def __init__(self, original, wanted):
        self.owners = {}
        modules = {}
        image = {tid: name for name, first, last in original.images for tid in range(first, last)}
        for tid in original.types:
            row = original.types[tid][1]
            if image[tid] not in modules:
                try:
                    modules[image[tid]] = original.module(image[tid])
                except ValueError:  # Nothing of it was compiled into code of its own.
                    modules[image[tid]] = 0, 0
            for index in range(row[9], row[9] + row[16]):
                method = struct.unpack_from("<7I4H", original.m, original.h[12] + index * 36)
                count, table = modules[image[tid]]
                token = method[6] & 0xFFFFFF
                address = original.qword(table + (token - 1) * 8) if 0 < token <= count else 0
                if address:
                    self.owners.setdefault(address, (tid, method[0]))
        self.original, self.starts = original, sorted(self.owners)
        self.calls = {address: [] for address in wanted}
        for start, end, offset in original.im.segments if hasattr(original, "im") else original.segments:
            for at, (word,) in enumerate(struct.iter_unpack("<I", original.b[offset:offset + (end - start) // 4 * 4])):
                if word & 0x7C000000 == 0x14000000:
                    delta = word & 0x3FFFFFF
                    target = start + 4 * (at + (delta - (1 << 26) if delta & 1 << 25 else delta))
                    if target in self.calls:
                        self.calls[target].append(start + 4 * at)

    def size(self, address):
        return self.starts[bisect.bisect_right(self.starts, address)] - address

    def callers(self, address):
        """The type and the method of every branch to it."""
        found = []
        for call in self.calls[address]:
            tid, name = self.owners[self.starts[bisect.bisect_right(self.starts, call) - 1]]
            found.append((tid, self.original.string(name)))
        return found


def derive(original, platform):
    found = {name: original.method(owner, method, len(types), types) for name, (owner, method, types) in {**PINNED, **CALLED}.items()}
    places = {name: int(row["rva"], 16) for name, row in found.items()}
    code = Code(original, set(places.values()))
    need({name: (f"{PINNED[name][0]}.{PINNED[name][1]}", places[name], code.size(places[name]), found[name]["prefix"]) for name in PINNED}
         == header_pins(HEADER.read_text(), platform), platform + "_pins_differ")

    def inside(name, caller):
        """Whether ``caller`` branches to it, and every call comes back inside of what the header calls ``caller``."""
        return [call for call in code.calls[places[name]] if places[caller] <= call < places[caller] + code.size(places[caller]) - 4]
    need(len(inside("director_play", "live_play")) == 1, platform + "_live_starts_elsewhere")
    need(len(inside("fov_get", "outline")) >= 2, platform + "_outline_asks_elsewhere")
    types = {name: original.type_id(name) for name in STEPS}
    need({types[name] for name in STEPS} <= {owner for owner, _ in code.callers(places["timeline_play"])}, platform + "_photography_starts_elsewhere")
    brain = original.type_id(BRAIN)
    need(code.callers(places["focal_set"]) == [(brain, "PushStateToUnityCamera")], platform + "_focal_length_written_elsewhere")
    need(code.callers(places["push"]) == [(brain, "ProcessActiveCamera")]
         and (brain, "ManualUpdate") in code.callers(places["process"]) and (brain, "LateUpdate") in code.callers(places["update"]),
         platform + "_camera_work_differs")
    writers = {owner for owner, _ in code.callers(places["fov_set"])}
    need(brain in writers and writers - {brain} <= {original.type_id(name) for name in OTHERS}, platform + "_angle_written_elsewhere")
    return {}, {}


def main(argv=None):
    pins.run(__doc__, derive, argv, hooks=(), prefixes=("live_view_",))


if __name__ == "__main__":
    main()
