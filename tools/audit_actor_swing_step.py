#!/usr/bin/env python3
"""Prove what ``actor_swing_step.hpp`` reads, changes and calls in the original 6.1.1 clients.

Shares the options of ``audit_phone_subtitles.py``. Nothing is hooked here, so neither platform gets
a row in its profile; the header keeps the offsets and the pins of both and is compared here.
"""
from __future__ import annotations

import re

import audit_phone_subtitles as pins

need = pins.need
HEADER = pins.ROOT / "client-presentation/native/actor_swing_step.hpp"
SWING, RIGGING = "ActorSwing.", "UnityEngine.Animations.Rigging."
STREAM = "UnityEngine.Animations.AnimationStream"
METHODS = {
    "wind_numbers": (SWING + "ActorSwingManagerProperty", "Get", (STREAM,), SWING + "ActorSwingManagerPropertyData"),
    "wind_power": (SWING + "ActorSwingWindUtility", "CalcWindPower",
                   ("Unity.Mathematics.float3", SWING + "ActorSwingManagerPropertyData&", "System.Single"), "Unity.Mathematics.float3"),
    "root_known": (RIGGING + "ReadOnlyTransformHandle", "IsValid", (STREAM,), "System.Boolean"),
    "root_pose": (RIGGING + "ReadOnlyTransformHandle", "GetGlobalTR", (STREAM, "UnityEngine.Vector3&", "UnityEngine.Quaternion&"), "System.Void"),
}
JOB, ROW, FLESH, SIDE = (SWING + name for name in ("ActorSwingJob", "ActorSwingJobDynamicBone", "ActorSwingJobBreastBone", "ActorSwingJobBreastBoneSetting"))
CURVE, NUMBERS, HANDLES, HANDLE = (SWING + "ActorSwingJobBreastBoneCurve", SWING + "ActorSwingManagerPropertyData", SWING + "ActorSwingManagerProperty",
                                   RIGGING + "ReadOnlyTransformHandle")
# A name of the header, and the fields whose places add up to it; each is a value without an object header.
LAYOUT = {
    "swinging": [(JOB, "dynamicBones")], "flesh": [(JOB, "breastBones")],
    "up_keys": [(JOB, "breastBoneCurve"), (CURVE, "upKeyFrames")], "side_keys": [(JOB, "breastBoneCurve"), (CURVE, "sideKeyFrames")],
    "above": [(ROW, "parentIndex")], "below": [(ROW, "childIndex")], "home": [(ROW, "parentTx")], "place": [(ROW, "selfTx")],
    "speed": [(ROW, "childSpeed")], "numbers": [(ROW, "damping")], "wind": [(ROW, "useWindGlobalForce")], "warm": [(ROW, "prewarmCount")],
    "flesh_numbers": [(FLESH, "damping")], "flesh_warm": [(FLESH, "prewarmCount")],
}
JOB_LAYOUT = {"root": [(JOB, "<rootHandle>k__BackingField")], "wind": [(JOB, "<managerProperty>k__BackingField")],
              "wind_known": [(HANDLES, "valid")], "time": [(JOB, "_time")]}
SPEEDS = [[(FLESH, side + "BreastSetting"), (SIDE, "childSpeed")] for side in ("left", "right")]
# Numbers that the header copies together stand next to each other in this order.
RUNS = [(ROW, ("damping", "stiffness", "spring", "mass")), (FLESH, ("damping", "stiffness", "spring")),
        (SWING + "KeyframeData", ("time", "value", "inTangent", "outTangent", "inWeight", "outWeight"))]
WIND = [("weight", 0), ("swingPowerWeight", 4), ("rootWeight", 8), ("globalForce", 12), ("windDirection", 24), ("windPower", 36), ("prewarmCount", 80)]
PIN = re.compile(r'inline constexpr Pin (\w+)\{"([^"]+)", (0x[0-9a-f]+)u,\s*\{([^}]+)\}\};')


def header_pins(text, platform):
    """The pins of one platform: the iOS ones stand before the ``#else``."""
    ios, android = text.split("#ifdef IDOLY_DARWIN_BRIDGE\ninline", 1)[1].split("#endif", 1)[0].split("#else")
    part = "inline" + ios if platform == "ios" else android
    return {name: (title, int(rva, 16), bytes(int(value, 16) for value in raw.split(",")).hex())
            for name, title, rva, raw in PIN.findall(part)}


def header_layout(text, struct):
    body = text.split(f"struct {struct} {{", 1)[1].split("};", 1)[0]
    speeds = re.search(r"flesh_speeds\[2\] = \{([^}]+)\}", body)
    return ({name: int(value, 0) for name, value in re.findall(r"(\w+) = (0x[0-9a-f]+|\d+)", body)},
            [int(value, 0) for value in speeds[1].split(",")] if speeds else [])


def derive(original, platform):
    rows = {name: original.method(owner, method, len(types), types) for name, (owner, method, types, _) in METHODS.items()}
    need(all(row["return"] == METHODS[name][3] for name, row in rows.items()), platform + "_return_differs")
    text = HEADER.read_text()
    found = {name: (f"{METHODS[name][0]}.{row['name']}", int(row["rva"], 16), row["prefix"]) for name, row in rows.items()}
    need(found == header_pins(text, platform), platform + "_pins_differ")
    known = {}

    def place(path):
        return sum(known.setdefault(owner, original.fields(owner))[field]["offset"] - 16 for owner, field in path)
    layout, speeds = header_layout(text, "Layout")
    need({name: place(path) for name, path in LAYOUT.items()} == {name: value for name, value in layout.items() if name not in ("row", "flesh_row")}
         and [place(path) for path in SPEEDS] == speeds, platform + "_layout_differs")
    need({name: place(path) for name, path in JOB_LAYOUT.items()} == header_layout(text, "JobLayout")[0], platform + "_job_layout_differs")
    for owner, names in RUNS:
        need([place([(owner, name)]) - place([(owner, names[0])]) for name in names] == [4 * i for i in range(len(names))], platform + "_numbers_apart")
    need([(name, place([(NUMBERS, name)])) for name, _ in WIND] == WIND, platform + "_wind_differs")
    return {}, {}


def main(argv=None):
    pins.run(__doc__, derive, argv, hooks=(), prefixes=("actor_swing_step_",))


if __name__ == "__main__":
    main()
